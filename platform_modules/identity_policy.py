"""Synthetic, in-memory identity/policy teaching slice; not an authentication service."""
from dataclasses import dataclass, asdict

ACTIONS = frozenset({"data.read", "data.use"})
MASK = "[REDACTED]"

@dataclass(frozen=True)
class Subject:
    id: str
    org: str
    department: str
    role: str

@dataclass(frozen=True)
class Record:
    id: str
    org: str
    department: str
    owner: str
    collection: str
    fields: dict

@dataclass(frozen=True)
class Rule:
    id: str
    effect: str
    action: str
    collection: str
    role: str
    same_department: bool = False
    owner_only: bool = False
    fields: tuple = ()
    mask: tuple = ()

    def __post_init__(self):
        if self.effect not in {"allow", "deny"} or self.action not in ACTIONS:
            raise ValueError("unsupported policy effect/action")
        if not self.id or not self.collection or not self.role:
            raise ValueError("rule must identify scope")
        if not isinstance(self.fields, tuple) or not isinstance(self.mask, tuple):
            raise ValueError("field lists must be tuples")
        if not all(isinstance(x, str) and x for x in self.fields + self.mask):
            raise ValueError("field names must be nonempty")
        if self.effect == "deny" and (self.fields or self.mask):
            raise ValueError("deny rule applies to whole record")

@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    rules: tuple = ()
    visible_fields: tuple = ()
    masked_fields: tuple = ()

class Policy:
    """Admin-assigned in-memory roles and deny-first policies; trusted caller required."""
    def __init__(self, subjects, roles, policies):
        self.subjects = {(s.org, s.id): s for s in subjects}
        self.roles = {org: frozenset(names) for org, names in roles.items()}
        self.policies = {org: tuple(rules) for org, rules in policies.items()}
        for subject in self.subjects.values():
            if subject.role != "admin" and subject.role not in self.roles.get(subject.org, ()):
                raise ValueError("unknown role")

    def assign(self, org, admin_id, subject_id, role):
        admin = self.subjects.get((org, admin_id))
        target = self.subjects.get((org, subject_id))
        if not admin or admin.role != "admin" or not target:
            raise PermissionError("organization administrator required")
        if target.role == "admin" or role == "admin" or role not in self.roles.get(org, ()):
            raise ValueError("administrator assignment is outside this demo")
        self.subjects[(org, subject_id)] = Subject(target.id, org, target.department, role)

    def decide(self, org, actor_id, action, record):
        actor = self.subjects.get((org, actor_id))
        if not actor or record.org != org or action not in ACTIONS:
            return Decision(False, "no eligible scope")
        matches = tuple(r for r in self.policies.get(org, ())
            if r.action == action and r.collection == record.collection and r.role == actor.role
            and (not r.same_department or actor.department == record.department)
            and (not r.owner_only or actor.id == record.owner))
        denies = tuple(r.id for r in matches if r.effect == "deny")
        if denies:
            return Decision(False, "explicit deny", denies)
        allows = tuple(r for r in matches if r.effect == "allow")
        if not allows:
            return Decision(False, "no matching allow")
        visible = set().union(*(r.fields for r in allows)) & record.fields.keys()
        masked = set().union(*(r.mask for r in allows)) & visible
        return Decision(True, "matching allow", tuple(r.id for r in allows),
                        tuple(sorted(visible)), tuple(sorted(masked)))

    def project(self, org, actor, action, record):
        decision = self.decide(org, actor, action, record)
        if not decision.allowed:
            raise PermissionError("record not permitted")
        return {name: MASK if name in decision.masked_fields else record.fields[name]
                for name in decision.visible_fields}

    def simulate(self, org, actor, action, record):
        """Only decision metadata; never returns record values."""
        return asdict(self.decide(org, actor, action, record))

def fixture():
    subjects = [Subject("admin", "campus", "ops", "admin"),
                Subject("teacher", "campus", "cs", "reader"),
                Subject("student", "campus", "cs", "reader"),
                Subject("admin", "other", "ops", "admin")]
    roles = {"campus": {"reader", "reviewer"}, "other": {"reader"}}
    rules = [
        Rule("dept-read", "allow", "data.read", "courses", "reader",
             same_department=True, fields=("title", "feedback"), mask=("feedback",)),
        Rule("owner-read", "allow", "data.read", "courses", "reviewer",
             owner_only=True, fields=("title", "feedback"), mask=("feedback",)),
        Rule("owner-use", "allow", "data.use", "courses", "reviewer",
             owner_only=True, fields=("title",)),
        Rule("reviewer-restricted", "deny", "data.use", "restricted", "reviewer"),
    ]
    record = Record("sample", "campus", "cs", "teacher", "courses",
                    {"title": "Synthetic course", "feedback": "Synthetic private feedback", "internal": "Synthetic internal detail"})
    return Policy(subjects, roles, {"campus": rules}), record

def demo():
    policy, record = fixture()
    read = policy.simulate("campus", "teacher", "data.read", record)
    initial_use = policy.simulate("campus", "teacher", "data.use", record)
    policy.assign("campus", "admin", "teacher", "reviewer")
    approved_use = policy.simulate("campus", "teacher", "data.use", record)
    return {"01": {
        "organization": "synthetic campus",
        "identity_federation": "planned; no authentication performed",
        "read_decision": read,
        "initial_model_use": initial_use,
        "admin_assigned_role": "reviewer",
        "updated_model_use": approved_use,
        "masked_example": policy.project("campus", "teacher", "data.read", record),
        "limitations": "In-memory synthetic policy tutorial; not gateway enforcement or persistent IAM."
    }}
