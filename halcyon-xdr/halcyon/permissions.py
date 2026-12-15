"""Role capabilities for the simulated XDR team. This is not a real access-control product."""

READ = "read"
USERS_READ = "users.read"
USERS_WRITE = "users.write"
ALERT_ACK = "alert.acknowledge"
ALERT_ASSIGN = "alert.assign"
ALERT_ESCALATE = "alert.escalate"
ALERT_CLOSE = "alert.close"
HOST_CONTAIN = "host.contain"
HOST_SCAN = "host.scan"
HOST_FORENSICS = "host.forensics"
INCIDENT_NOTE = "incident.note"
INCIDENT_WRITE = "incident.write"
DATALAKE_HUNT = "datalake.hunt"

_READ = {READ}
_TRIAGE = {READ, ALERT_ACK, ALERT_ASSIGN, ALERT_ESCALATE, INCIDENT_NOTE}
_RESPOND = _TRIAGE | {ALERT_CLOSE, HOST_CONTAIN, HOST_SCAN, HOST_FORENSICS, INCIDENT_WRITE, DATALAKE_HUNT}
_HUNT = {READ, ALERT_ACK, HOST_SCAN, HOST_FORENSICS, INCIDENT_NOTE, INCIDENT_WRITE, DATALAKE_HUNT}
_CONTAIN = _RESPOND | {HOST_FORENSICS}
_DETECT = {READ, ALERT_ACK, INCIDENT_NOTE}
_LEAD = _CONTAIN | _HUNT | {USERS_READ}
_ADMIN = _LEAD | {USERS_WRITE}

ROLE_CAPABILITIES: dict[str, set[str]] = {
    "viewer": set(_READ),
    "executive": set(_READ),
    "mssp": set(_READ),
    "auditor": set(_READ) | {USERS_READ},
    "soc_t1": set(_TRIAGE),
    "soc_t2": set(_RESPOND),
    "analyst": set(_RESPOND),
    "threat_hunter": set(_HUNT),
    "incident_responder": set(_CONTAIN),
    "detection_engineer": set(_DETECT),
    "soc_manager": set(_LEAD),
    "admin": set(_ADMIN),
    "platform_admin": set(_ADMIN),
    "msp_analyst": set(_READ) | {ALERT_ACK, ALERT_ESCALATE, INCIDENT_NOTE, DATALAKE_HUNT},
}

ROLE_LABELS = {
    "viewer": "Viewer",
    "executive": "Executive Viewer",
    "mssp": "MSSP Viewer",
    "auditor": "Compliance Auditor",
    "soc_t1": "SOC Analyst Tier 1",
    "soc_t2": "SOC Analyst Tier 2",
    "analyst": "Analyst",
    "threat_hunter": "Threat Hunter",
    "incident_responder": "Incident Responder",
    "detection_engineer": "Detection Engineer",
    "soc_manager": "SOC Manager",
    "admin": "Security Admin",
    "platform_admin": "Platform Admin",
    "msp_analyst": "MSP Analyst",
}

ROLES = tuple(ROLE_CAPABILITIES)
ADMIN_ROLES = ("admin", "platform_admin")
ASSIGNABLE_ROLES = tuple(
    sorted(
        role
        for role, caps in ROLE_CAPABILITIES.items()
        if ALERT_ACK in caps or INCIDENT_WRITE in caps
    )
)


def has_capability(role: str, capability: str) -> bool:
    return capability in ROLE_CAPABILITIES.get(role, set())


def role_label(role: str) -> str:
    return ROLE_LABELS.get(role, role)
