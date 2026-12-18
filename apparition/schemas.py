from pydantic import BaseModel, Field


class ErrorBody(BaseModel):
    code: str
    message: str


class ErrorEnvelope(BaseModel):
    ok: bool = False
    error: ErrorBody


class PublicUser(BaseModel):
    id: int
    username: str
    display_name: str
    role: str
    role_label: str | None = None
    email: str | None = None
    active: bool | None = None
    created_at: str | None = None
    last_login_at: str | None = None


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)


class LoginData(BaseModel):
    token: str
    expires_at: str
    user: PublicUser


class LoginEnvelope(BaseModel):
    ok: bool
    data: LoginData


class OkUser(BaseModel):
    ok: bool
    data: PublicUser


class LogoutData(BaseModel):
    revoked: bool


class LogoutEnvelope(BaseModel):
    ok: bool
    data: LogoutData


class AlertModel(BaseModel):
    id: int
    title: str
    severity: str
    status: str
    summary: str
    detection_name: str
    host_id: int | None
    hostname: str | None
    assignee_id: int | None
    assignee: str | None
    last_note: str | None
    created_at: str
    updated_at: str
    simulated: bool


class Meta(BaseModel):
    count: int
    limit: int | None = None
    offset: int | None = None
    total: int | None = None


class AlertEnvelope(BaseModel):
    ok: bool
    data: AlertModel


class AlertListEnvelope(BaseModel):
    ok: bool
    data: list[AlertModel]
    meta: Meta


class AssignRequest(BaseModel):
    assignee_id: int


class NoteBody(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)
    note: str | None = Field(default=None, max_length=2000)


class HostModel(BaseModel):
    id: int
    hostname: str
    ip: str
    os: str
    status: str
    risk: str
    agent_version: str
    last_seen: str
    last_scan: dict | None = None
    last_forensics: dict | None = None
    open_alert_count: int
    simulated: bool


class HostEnvelope(BaseModel):
    ok: bool
    data: HostModel


class HostListEnvelope(BaseModel):
    ok: bool
    data: list[HostModel]
    meta: Meta


class NoteModel(BaseModel):
    id: int
    author_id: int
    author: str
    body: str
    created_at: str


class IncidentSummary(BaseModel):
    id: int
    title: str
    severity: str
    status: str
    summary: str
    owner_id: int | None
    owner: str | None
    created_at: str
    updated_at: str
    note_count: int
    simulated: bool


class IncidentDetail(IncidentSummary):
    notes: list[NoteModel]


class IncidentEnvelope(BaseModel):
    ok: bool
    data: IncidentDetail


class IncidentListEnvelope(BaseModel):
    ok: bool
    data: list[IncidentSummary]
    meta: Meta


class IncidentCreate(BaseModel):
    title: str = Field(min_length=3, max_length=160)
    severity: str
    summary: str = Field(min_length=1, max_length=2000)


class IncidentUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=160)
    severity: str | None = None
    status: str | None = None
    summary: str | None = Field(default=None, max_length=2000)
    owner_id: int | None = None


class IncidentNoteCreate(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


class UserModel(BaseModel):
    id: int
    username: str
    display_name: str
    role: str
    role_label: str | None = None
    email: str | None = None
    active: bool
    created_at: str
    last_login_at: str | None = None
    api_key: str | None = None


class UserEnvelope(BaseModel):
    ok: bool
    data: UserModel


class UserListEnvelope(BaseModel):
    ok: bool
    data: list[UserModel]
    meta: Meta


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[a-z0-9_-]+$")
    display_name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=8, max_length=200)
    role: str
    email: str | None = Field(default=None, max_length=120)


class PersonModel(BaseModel):
    id: int
    username: str
    display_name: str
    email: str | None = None
    role: str
    role_label: str
    active: bool
    last_login_at: str | None = None
    activity_count: int
    login_count: int


class PersonListEnvelope(BaseModel):
    ok: bool
    data: list[PersonModel]
    meta: Meta


class UserUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=80)
    role: str | None = None
    active: bool | None = None


class RotateData(BaseModel):
    id: int
    username: str
    api_key: str


class RotateEnvelope(BaseModel):
    ok: bool
    data: RotateData


class DirectoryEntry(BaseModel):
    id: int
    username: str
    display_name: str
    role: str


class DirectoryEnvelope(BaseModel):
    ok: bool
    data: list[DirectoryEntry]
    meta: Meta


class TelemetryEvent(BaseModel):
    id: int
    timestamp: str
    actor: str
    source: str
    source_ip: str
    user_agent: str
    action: str
    target: str
    result: str
    session_id: str
    request_id: str
    details: dict


class TelemetryEnvelope(BaseModel):
    ok: bool
    data: list[TelemetryEvent]
    meta: Meta


class HealthData(BaseModel):
    product: str
    simulation: bool
    version: str
    scanning: bool
    outbound_forwarding: bool
    docs: str


class HealthEnvelope(BaseModel):
    ok: bool
    data: HealthData


class ChartBar(BaseModel):
    label: str
    date: str
    count: int
    pct: int


class DashboardCounts(BaseModel):
    open_alerts: int
    critical_open: int
    isolated_hosts: int
    offline_hosts: int
    online_hosts: int
    hosts: int
    open_incidents: int


class DashboardData(BaseModel):
    counts: DashboardCounts
    severity: dict[str, int]
    chart: list[ChartBar]
    recent_alerts: list[AlertModel]
    hosts: list[HostModel]
    recent_incidents: list[IncidentSummary]
    simulated: bool


class DashboardEnvelope(BaseModel):
    ok: bool
    data: DashboardData
