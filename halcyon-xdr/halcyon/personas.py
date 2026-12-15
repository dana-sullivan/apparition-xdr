"""Seeded SOC personas. Passwords are public demo credentials, not secrets."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Persona:
    username: str
    password: str
    display_name: str
    email: str
    role: str
    api_key: str
    user_agent: str
    source_ip: str
    msp_id: str = ""


PERSONAS = (
    Persona(
        "t1-maya",
        "Halcyon-Maya!24",
        "Maya Chen",
        "maya.chen@halcyon.example",
        "soc_t1",
        "hk_demo_maya_11a0c3e5b721",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) HalcyonUI/1.0 Maya",
        "10.24.8.21",
    ),
    Persona(
        "t1-luis",
        "Halcyon-Luis!24",
        "Luis Ortega",
        "luis.ortega@halcyon.example",
        "soc_t1",
        "hk_demo_luis_22b1d4f6c832",
        "Mozilla/5.0 (Windows NT 10.0; Win64) HalcyonUI/1.0 Luis",
        "10.24.8.22",
    ),
    Persona(
        "t1-priya",
        "Halcyon-Priya!24",
        "Priya Shah",
        "priya.shah@halcyon.example",
        "soc_t1",
        "hk_demo_priya_33c2e5a7d943",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 15_1) HalcyonUI/1.0 Priya",
        "10.24.8.23",
    ),
    Persona(
        "t2-noah",
        "Halcyon-Noah!24",
        "Noah Okonkwo",
        "noah.okonkwo@halcyon.example",
        "soc_t2",
        "hk_demo_noah_44d3f6b8ea54",
        "Mozilla/5.0 (X11; Linux x86_64) HalcyonUI/1.0 Noah",
        "10.24.8.31",
    ),
    Persona(
        "hunt-elena",
        "Halcyon-Elena!24",
        "Elena Voss",
        "elena.voss@halcyon.example",
        "threat_hunter",
        "hk_demo_elena_55e4a7c9fb65",
        "HalcyonAgent/1.0 (threat-hunter; elena)",
        "10.24.8.41",
    ),
    Persona(
        "ir-samir",
        "Halcyon-Samir!24",
        "Samir Haddad",
        "samir.haddad@halcyon.example",
        "incident_responder",
        "hk_demo_samir_66f5b8d0ac76",
        "Mozilla/5.0 (Windows NT 10.0; Win64) HalcyonUI/1.0 Samir",
        "10.24.8.51",
    ),
    Persona(
        "det-grace",
        "Halcyon-Grace!24",
        "Grace Ivers",
        "grace.ivers@halcyon.example",
        "detection_engineer",
        "hk_demo_grace_7706c9e1bd87",
        "HalcyonAgent/1.0 (detection-engineering; grace)",
        "10.24.8.61",
    ),
    Persona(
        "mgr-quinn",
        "Halcyon-Quinn!24",
        "Quinn Adler",
        "quinn.adler@halcyon.example",
        "soc_manager",
        "hk_demo_quinn_8817d0f2ce98",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) HalcyonUI/1.0 Quinn",
        "10.24.8.71",
    ),
    Persona(
        "plat-robin",
        "Halcyon-Robin!24",
        "Robin Cho",
        "robin.cho@halcyon.example",
        "platform_admin",
        "hk_demo_robin_9928e1a3df09",
        "HalcyonAgent/1.0 (platform-admin; robin)",
        "10.24.8.81",
    ),
    Persona(
        "audit-casey",
        "Halcyon-Casey!24",
        "Casey Nguyen",
        "casey.nguyen@halcyon.example",
        "auditor",
        "hk_demo_casey_aa39f2b4e010",
        "Mozilla/5.0 (Windows NT 10.0; Win64) HalcyonUI/1.0 Casey",
        "10.24.8.91",
    ),
    Persona(
        "exec-morgan",
        "Halcyon-Morgan!24",
        "Morgan Blake",
        "morgan.blake@halcyon.example",
        "executive",
        "hk_demo_morgan_bb4a03c5f121",
        "Mozilla/5.0 (iPad; CPU OS 17_5 like Mac OS X) HalcyonUI/1.0 Morgan",
        "10.24.8.101",
    ),
    Persona(
        "mssp-riley",
        "Halcyon-Riley!24",
        "Riley Park",
        "riley.park@halcyon.example",
        "mssp",
        "hk_demo_riley_cc5b14d6a232",
        "HalcyonMSSP/1.0 (read-only; riley)",
        "10.24.8.111",
    ),
    Persona(
        "msp-owen",
        "Halcyon-Owen!24",
        "Owen Pell",
        "owen.pell@hearthstone.example",
        "msp_analyst",
        "hk_demo_owen_dd6c25e7b343",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) HalcyonUI/1.0 Owen",
        "10.24.9.11",
        "hearthstone",
    ),
    Persona(
        "msp-ada",
        "Halcyon-Ada!24",
        "Ada Brennan",
        "ada.brennan@northwatch.example",
        "msp_analyst",
        "hk_demo_ada_ee7d36f8c454",
        "Mozilla/5.0 (Windows NT 10.0; Win64) HalcyonUI/1.0 Ada",
        "10.24.9.21",
        "northwatch",
    ),
)
