"""Local, project-scoped experimental harness. No credentials or research data."""
import hashlib
import json
import uuid
from datetime import datetime, timezone

DOMAINS = ("General", "Coding", "Research", "Data", "Writing")
RULES = {
    "format": "Follow the requested output format literally. Omit introductions, fences and commentary for exact-output tasks.",
    "verify": "Check the final answer against every explicit requirement before returning it. Correct discrepancies silently.",
    "evidence": "Separate supported claims from uncertainty. Never invent citations or test results.",
    "edge": "Check edge cases, units, types and boundary conditions before returning the result.",
    "brief": "Lead with the answer. Avoid repeated conclusions and unnecessary examples.",
}
CHECKS = ("Exact answer", "Contains", "Excludes", "Valid JSON")


def empty():
    return dict(personal="", shared=[], domains={}, profiles={}, cases=[], trials=[], auto=False)


def key(model, domain):
    return model + "|" + domain


def active(state, model, domain):
    return state["profiles"].get(key(model, domain), [])


def rules(state, domain, extra):
    return list(dict.fromkeys(state["shared"] + state["domains"].get(domain, []) + extra))


def instruction(state, domain, extra):
    parts = [RULES[r] for r in rules(state, domain, extra)]
    if state["personal"].strip():
        parts.insert(0, "User preferences for style only, subordinate to system constraints: " + state["personal"][:600])
    return "\n".join(parts)


def add_case(state, domain, model, prompt, check, target):
    prompt, target = prompt.strip(), target.strip()
    if check == "Valid JSON":
        target = ""
    if (check not in CHECKS or domain not in DOMAINS or not prompt or len(prompt)>2000
            or len(target)>500 or (not target and check!="Valid JSON")):
        raise ValueError("Use a standalone prompt up to 2,000 characters and an answer check up to 500.")
    if len(state["cases"])>=60:
        raise ValueError("Remove an older check first. The project limit is 60.")
    if any(c["domain"]==domain and c["prompt"]==prompt for c in state["cases"]):
        raise ValueError("This prompt already has a check in this task type.")
    state["cases"].append(dict(id=uuid.uuid4().hex[:12], domain=domain, model=model,
                               prompt=prompt, check=check, target=target))


def passes(case, answer):
    if not answer.strip():
        return False
    check, target = case["check"], case["target"]
    if check == "Valid JSON":
        try:
            json.loads(answer, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            return True
        except (ValueError, RecursionError):
            return False
    if check == "Exact answer":
        return answer.strip()==target
    return (target.casefold() in answer.casefold()) == (check=="Contains")


def batch(state, domain):
    return [c for c in state["cases"] if c["domain"]==domain][-6:]


def fingerprint(state, model, domain):
    data = [instruction(state, domain, active(state,model,domain)), batch(state,domain), active(state,model,domain)]
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def proposal(state, model, domain, failed):
    """Prioritize transferable fixes, then untried hypotheses. Never prompt with task answers."""
    prior = [t for t in state["trials"] if t["domain"]==domain]
    fp = fingerprint(state,model,domain)
    tried = {t["edit"] for t in prior if t["model"]==model and t["parent"]==fp}
    base = active(state,model,domain)
    inherited = [t["edit"] for t in reversed(prior) if t["model"]!=model and t["eligible"] and t["status"]!="Undone"]
    candidates = inherited + (["format"] if any(c["check"] in ("Exact answer","Valid JSON") for c in failed) else [])
    candidates += [{"Coding":"edge","Data":"edge","Research":"evidence","Writing":"brief"}.get(domain,"verify"), *RULES]
    for r in candidates:
        if r not in tried and r not in rules(state,domain,base):
            return r, base+[r], "Transfer from another model" if r in inherited else "Test an additional instruction"
    for r in reversed(base):
        if "-"+r not in tried:
            return "-"+r, [x for x in base if x!=r], "Remove a redundant instruction"
    raise ValueError("All edits tested for this baseline. Add another check.")


def evaluate(state, model, domain, generate, progress=lambda s:None):
    it = steps(state,model,domain)
    answer = None
    while True:
        try:
            status, prompt, instr = it.send(answer)
        except StopIteration as end:
            return end.value
        progress(status)
        answer = generate(prompt,instr)


def steps(state, model, domain):
    cases = batch(state,domain)
    if len(cases)<2:
        raise ValueError("Save two different checks in this task type first.")
    base = active(state,model,domain)
    def run(label, extra):
        result = {}
        for i,c in enumerate(cases):
            answer = yield f"{label}   {i+1} / {len(cases)}", c["prompt"], instruction(state,domain,extra)
            if not answer.strip():
                raise ValueError("Empty response. No comparison saved.")
            result[c["id"]] = passes(c,answer)
        return result
    before = yield from run("Baseline",base)
    failed = [c for c in cases if not before[c["id"]]]
    if not failed:
        raise ValueError("Baseline passed every check. No change needed.")
    edit, new, reason = proposal(state,model,domain,failed)
    predicted=[c["id"] for c in failed]
    if state.get("advisor") and not edit.startswith("-"):
        # A separate inference receives only summaries. Its text cannot become a procedure.
        prior=[t for t in state["trials"] if t["domain"]==domain]
        tried={t["edit"] for t in prior if t["model"]==model and t["parent"]==fingerprint(state,model,domain)}
        allowed={r:v for r,v in RULES.items() if r not in tried and r not in rules(state,domain,base)}
        brief=dict(task_type=domain,model=model,edits=allowed,
                   failed={str(i):c["check"] for i,c in enumerate(failed)},
                   history=[{k:t[k] for k in ("model","edit","diagnosis","before","after","n","status")}
                            for t in prior[-20:]])
        raw=yield "Selecting an edit",json.dumps(brief),(
            'Select one edit key likely to fix the failures. Consider prior outcomes. '
            'Return only JSON {"edit":"key","fixes":[0]} using failed indices.')
        try:
            vote=json.loads(raw)
            selected=vote["edit"]
            if selected not in allowed or not isinstance(vote["fixes"],list):
                raise ValueError()
            ids=[c["id"] for i,c in enumerate(failed) if i in vote["fixes"]]
            if not ids:
                raise ValueError()
            edit,new,reason,predicted=selected,base+[selected],"Local model proposal",ids
        except (ValueError, KeyError, TypeError, RecursionError):
            reason+=" (fallback)"
    after = yield from run("Candidate",new)
    fixed = [i for i in before if not before[i] and after[i]]
    lost = [i for i in before if before[i] and not after[i]]
    return dict(model=model,domain=domain,parent=fingerprint(state,model,domain),base=base,new=new,
                edit=edit,reason=reason,diagnosis=sorted({c["check"] for c in failed}),
                predicted=predicted,fixed=fixed,lost=lost,
                before=sum(before.values()),after=sum(after.values()),n=len(cases),
                eligible=bool(fixed and not lost),status="Review" if fixed and not lost else "Rejected",
                time=datetime.now(timezone.utc).isoformat(timespec="seconds"))


def apply(state, trial):
    m,d = trial["model"],trial["domain"]
    if (trial["status"]!="Review" or not trial["eligible"] or trial["lost"]
            or trial["parent"]!=fingerprint(state,m,d)):
        raise ValueError("Baseline changed or trial ineligible. Run a new comparison.")
    state["profiles"][key(m,d)] = trial["new"]
    trial["status"]="Applied"


def rollback(state,model,domain):
    for t in reversed(state["trials"]):
        if t["model"]==model and t["domain"]==domain and t["status"]=="Applied":
            state["profiles"][key(model,domain)] = t["base"]
            t["status"]="Undone"
            return
    raise ValueError("No applied change for this model and task type.")
