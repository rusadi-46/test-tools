"""Penyimpanan hasil impor (SQLite default, ganti lewat UAT_DB_URL). ID memakai UUID."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import JSON, event, exists, func, DateTime, ForeignKey, Integer, String, Text, create_engine, inspect, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, selectinload

from .importer import SheetResult

ROOT = Path(__file__).resolve().parent.parent


def _id() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "uat_projects"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    base_url: Mapped[str] = mapped_column(String(500), default="")
    # {"proxy": {"server","username","password"}, "cookies": [{"name","value"}]}; nilai boleh ${env:UAT_*}
    network: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    suites: Mapped[list["Suite"]] = relationship(cascade="all, delete-orphan")


class Suite(Base):
    __tablename__ = "uat_test_suites"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("uat_projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    source_file: Mapped[str] = mapped_column(String(300), default="")
    source_sheet: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    cases: Mapped[list["TestCase"]] = relationship(cascade="all, delete-orphan", order_by="TestCase.position")


class TestCase(Base):
    __test__ = False  # bukan test pytest
    __tablename__ = "uat_test_cases"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    suite_id: Mapped[str] = mapped_column(ForeignKey("uat_test_suites.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    code: Mapped[str] = mapped_column(String(200))
    name: Mapped[str] = mapped_column(Text, default="")
    expected: Mapped[str] = mapped_column(Text, default="")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    steps: Mapped[list["TestStep"]] = relationship(cascade="all, delete-orphan", order_by="TestStep.position")


class TestStep(Base):
    __test__ = False
    __tablename__ = "uat_test_steps"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    case_id: Mapped[str] = mapped_column(ForeignKey("uat_test_cases.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    source_row: Mapped[int] = mapped_column(Integer)
    action: Mapped[str | None] = mapped_column(String(100), nullable=True)
    raw_action: Mapped[str | None] = mapped_column(String(200), nullable=True)
    target: Mapped[str] = mapped_column(Text, default="")
    value: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    implemented: Mapped[bool] = mapped_column(default=False)


class Flow(Base):
    """Flow reusable: urutan step bernama (mis. Login) yang disalin ke test case lewat editor."""
    __tablename__ = "uat_flows"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    steps: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Execution(Base):
    __tablename__ = "uat_executions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    suite_id: Mapped[str] = mapped_column(ForeignKey("uat_test_suites.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="running")
    headed: Mapped[bool] = mapped_column(default=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CaseResult(Base):
    __tablename__ = "uat_execution_results"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    execution_id: Mapped[str] = mapped_column(ForeignKey("uat_executions.id"), index=True)
    case_id: Mapped[str] = mapped_column(String(36), index=True)  # tanpa FK: case boleh dihapus, hasil tetap utuh
    position: Mapped[int] = mapped_column(Integer, default=0)  # urutan eksekusi case dalam run
    # snapshot saat run, agar laporan lama tidak berubah ketika step/case diedit
    code: Mapped[str] = mapped_column(String(200), default="")
    name: Mapped[str] = mapped_column(Text, default="")
    expected: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20))
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    steps: Mapped[list["StepResultRow"]] = relationship(cascade="all, delete-orphan", order_by="StepResultRow.position")


class StepResultRow(Base):
    __tablename__ = "uat_step_results"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    case_result_id: Mapped[str] = mapped_column(ForeignKey("uat_execution_results.id"), index=True)
    step_id: Mapped[str] = mapped_column(String(36), index=True)
    position: Mapped[int] = mapped_column(Integer)
    action: Mapped[str | None] = mapped_column(String(100), nullable=True)
    target: Mapped[str] = mapped_column(Text, default="")
    value: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20))
    error: Mapped[str] = mapped_column(Text, default="")
    note: Mapped[str] = mapped_column(Text, default="")  # info untuk step lulus (mis. baseline dibuat)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    url: Mapped[str] = mapped_column(Text, default="")


class Evidence(Base):
    """Bukti terhubung ke execution, test case, dan step. kind: screenshot | console | network."""
    __tablename__ = "uat_evidence"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_id)
    execution_id: Mapped[str] = mapped_column(ForeignKey("uat_executions.id"), index=True)
    case_id: Mapped[str] = mapped_column(String(36), index=True)
    step_id: Mapped[str] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    path: Mapped[str] = mapped_column(Text, default="")  # relatif terhadap folder execution; kosong untuk console/network
    note: Mapped[str] = mapped_column(Text, default="")


_engine = None


def engine():
    global _engine
    if _engine is None:
        url = os.environ.get("UAT_DB_URL")
        if not url:
            (ROOT / "data").mkdir(exist_ok=True)
            url = f"sqlite:///{ROOT / 'data' / 'uat.db'}"
        _engine = create_engine(url)
        if _engine.dialect.name == "sqlite" and os.environ.get("UAT_SQLITE_WAL", "1") != "0":
            # UAT_SQLITE_WAL=0 untuk database di NFS/SMB, tempat WAL tidak andal. WAL: pembaca (polling UI) tidak memblokir penulis (thread runner) dan sebaliknya; NORMAL cukup aman di WAL
            @event.listens_for(_engine, "connect")
            def _sqlite_pragmas(dbapi_conn, _):
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA synchronous=NORMAL")
                cur.close()
        Base.metadata.create_all(_engine)
        _add_missing_columns(_engine)
    return _engine


def _add_missing_columns(eng) -> None:
    """create_all tidak menambah kolom ke tabel yang sudah ada, sehingga DB buatan versi lama gagal menyimpan hasil
    ("no column named ..."). Kolom yang hilang ditambah lewat ALTER TABLE; hanya menambah, tidak pernah mengubah atau menghapus data."""
    insp = inspect(eng)
    prep = eng.dialect.identifier_preparer
    with eng.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                ddl = f"ALTER TABLE {prep.quote(table.name)} ADD COLUMN {prep.quote(col.name)} {col.type.compile(eng.dialect)}"
                if not col.nullable:
                    # kolom NOT NULL wajib punya default agar baris lama valid
                    ddl += " NOT NULL DEFAULT " + ("0" if isinstance(col.type, Integer) else "''")
                conn.execute(text(ddl))


def reset_engine(url: str | None = None) -> None:
    """Dipakai test untuk mengarahkan ke DB sementara."""
    global _engine
    if url:
        os.environ["UAT_DB_URL"] = url
    _engine = None


def save_import(project_name: str, base_url: str, source_file: str, sheets: list[SheetResult]) -> dict:
    """Simpan sheet terpilih. Project dengan nama sama dipakai ulang; suite per sheet selalu baru."""
    with Session(engine()) as s, s.begin():
        proj = s.scalar(select(Project).where(Project.name == project_name))
        if proj is None:
            proj = Project(name=project_name, base_url=base_url)
            s.add(proj)
        elif base_url:
            proj.base_url = base_url
        n_cases = n_steps = 0
        for sh in sheets:
            suite = Suite(name=sh.name, source_file=source_file, source_sheet=sh.name)
            proj.suites.append(suite)
            for pos, c in enumerate(sh.cases, 1):
                tc = TestCase(position=pos, code=c.code, name=c.name, expected=c.expected, meta=c.meta)
                tc.steps = [TestStep(position=st.order, source_row=st.row, action=st.action,
                                     raw_action=st.raw_action, target=st.target, value=st.value,
                                     description=st.description, implemented=st.implemented)
                            for st in c.steps]
                suite.cases.append(tc)
                n_cases += 1
                n_steps += len(tc.steps)
        s.flush()
        return {"project_id": proj.id, "suites": len(sheets), "cases": n_cases, "steps": n_steps}


def list_projects() -> list[dict]:
    with Session(engine()) as s:
        # jumlah case dihitung di database; len(su.cases) memuat ribuan objek TestCase hanya untuk dihitung
        counts = dict(s.execute(select(TestCase.suite_id, func.count()).group_by(TestCase.suite_id)).all())
        return [{"id": p.id, "name": p.name, "base_url": p.base_url, "network": p.network or {},
                 "suites": [{"id": su.id, "name": su.name, "cases": counts.get(su.id, 0)} for su in p.suites]}
                for p in s.scalars(select(Project).options(selectinload(Project.suites)).order_by(Project.created_at))]


def get_project_network(project_id: str) -> dict:
    with Session(engine()) as s:
        p = s.get(Project, project_id)
        return dict(p.network or {}) if p else {}


def set_project_network(project_id: str, network: dict) -> bool:
    with Session(engine()) as s, s.begin():
        p = s.get(Project, project_id)
        if p is None:
            return False
        p.network = network
        return True


def _purge_suite(s: Session, su: "Suite") -> list[str]:
    """Hapus suite beserta seluruh execution, hasil, dan bukti miliknya. Return id execution yang terhapus."""
    ex_ids = list(s.scalars(select(Execution.id).where(Execution.suite_id == su.id)))
    for eid in ex_ids:
        s.execute(Evidence.__table__.delete().where(Evidence.execution_id == eid))
        for cr in s.scalars(select(CaseResult).where(CaseResult.execution_id == eid)):
            s.delete(cr)  # cascade ke StepResultRow
        s.flush()
        s.delete(s.get(Execution, eid))
    s.delete(su)
    return ex_ids


def suite_scope(suite_id: str) -> dict | None:
    """Ringkasan dampak hapus suite: project dan jumlah execution."""
    with Session(engine()) as s:
        su = s.get(Suite, suite_id)
        if su is None:
            return None
        n = s.scalar(select(func.count()).select_from(Execution).where(Execution.suite_id == su.id))
        return {"project_id": su.project_id, "suite_ids": [su.id], "executions": n}


def project_scope(project_id: str) -> dict | None:
    with Session(engine()) as s:
        p = s.get(Project, project_id)
        if p is None:
            return None
        ids = [su.id for su in p.suites]
        n = s.scalar(select(func.count()).select_from(Execution).where(Execution.suite_id.in_(ids))) if ids else 0
        return {"project_id": p.id, "suite_ids": ids, "executions": n}


def delete_suite(suite_id: str) -> dict | None:
    """Hapus suite + riwayat run-nya. Return {project_id, execution_ids} atau None bila tidak ada."""
    with Session(engine()) as s, s.begin():
        su = s.get(Suite, suite_id)
        if su is None:
            return None
        pid = su.project_id
        return {"project_id": pid, "execution_ids": _purge_suite(s, su)}


def delete_project(project_id: str) -> dict | None:
    with Session(engine()) as s, s.begin():
        p = s.get(Project, project_id)
        if p is None:
            return None
        ex_ids = [e for su in list(p.suites) for e in _purge_suite(s, su)]
        s.flush()
        s.expire(p)
        s.delete(p)
        return {"project_id": project_id, "execution_ids": ex_ids}


def get_suite(suite_id: str) -> dict | None:
    with Session(engine()) as s:
        # eager load: tanpa ini setiap case memicu query tersendiri untuk step-nya (N+1)
        su = s.get(Suite, suite_id, options=[selectinload(Suite.cases).selectinload(TestCase.steps)])
        if su is None:
            return None
        return {"id": su.id, "name": su.name, "project_id": su.project_id,
                "base_url": s.get(Project, su.project_id).base_url, "cases": [
            {"id": c.id, "code": c.code, "name": c.name, "expected": c.expected, "meta": c.meta,
             "steps": [{"id": st.id, "order": st.position, "row": st.source_row, "action": st.action,
                        "raw_action": st.raw_action, "target": st.target, "value": st.value,
                        "description": st.description, "implemented": st.implemented} for st in c.steps]}
            for c in su.cases]}



def replace_steps(case_id: str, steps: list[dict]) -> bool:
    """Ganti seluruh step test case (urutan = urutan list). Tabel hasil lama tetap menunjuk ke step_id lama."""
    with Session(engine()) as s, s.begin():
        tc = s.get(TestCase, case_id)
        if tc is None:
            return False
        tc.steps = [TestStep(position=i, source_row=st.get("row") or 0, action=st["action"], raw_action=st.get("raw_action"),
                             target=st.get("target", ""), value=st.get("value", ""),
                             description=st.get("description", ""), implemented=st["implemented"])
                    for i, st in enumerate(steps, 1)]
        return True


def create_execution(suite_id: str, headed: bool) -> str:
    with Session(engine()) as s, s.begin():
        ex = Execution(suite_id=suite_id, headed=headed)
        s.add(ex)
        s.flush()
        return ex.id


def save_case_result(execution_id: str, case: dict, status: str, duration_ms: int,
                     steps: list[dict], evidence: list[dict]) -> None:
    with Session(engine()) as s, s.begin():
        pos = s.scalar(select(func.count()).select_from(CaseResult).where(CaseResult.execution_id == execution_id))
        s.add(CaseResult(execution_id=execution_id, position=pos, case_id=case["id"], code=case["code"], name=case["name"],
                         expected=case["expected"], status=status, duration_ms=duration_ms,
                         steps=[StepResultRow(**st) for st in steps]))
        for ev in evidence:
            s.add(Evidence(execution_id=execution_id, case_id=case["id"], **ev))


def finish_execution(execution_id: str, status: str) -> None:
    with Session(engine()) as s, s.begin():
        ex = s.get(Execution, execution_id)
        ex.status, ex.finished_at = status, _now()


def get_execution(execution_id: str) -> dict | None:
    with Session(engine()) as s:
        ex = s.get(Execution, execution_id)
        if ex is None:
            return None
        su = s.get(Suite, ex.suite_id)
        results = s.scalars(select(CaseResult).options(selectinload(CaseResult.steps))
                            .where(CaseResult.execution_id == ex.id).order_by(CaseResult.position)).all()
        ev = s.scalars(select(Evidence).where(Evidence.execution_id == ex.id)).all()
        return {"id": ex.id, "suite_id": ex.suite_id, "suite": su.name, "project_id": su.project_id,
                "project": s.get(Project, su.project_id).name, "base_url": s.get(Project, su.project_id).base_url,
                "status": ex.status, "headed": ex.headed,
                "started_at": ex.started_at.isoformat(), "finished_at": ex.finished_at.isoformat() if ex.finished_at else None,
                "results": [{"case_id": r.case_id, "code": r.code, "name": r.name, "expected": r.expected,
                             "status": r.status, "duration_ms": r.duration_ms,
                             "steps": [{"step_id": st.step_id, "position": st.position, "action": st.action, "target": st.target,
                                        "value": st.value, "description": st.description, "status": st.status,
                                        "error": st.error, "note": st.note, "duration_ms": st.duration_ms, "url": st.url} for st in r.steps]}
                            for r in results],
                "evidence": [{"step_id": e.step_id, "case_id": e.case_id, "kind": e.kind, "path": e.path, "note": e.note} for e in ev]}


def execution_project_id(execution_id: str) -> str | None:
    with Session(engine()) as s:
        ex = s.get(Execution, execution_id)
        return s.get(Suite, ex.suite_id).project_id if ex else None


def failed_case_ids(execution_id: str) -> list[str]:
    with Session(engine()) as s:
        return [r.case_id for r in s.scalars(select(CaseResult).where(
            CaseResult.execution_id == execution_id, CaseResult.status == "FAILED"))]


def list_executions(limit: int = 20) -> list[dict]:
    with Session(engine()) as s:
        rows = s.execute(select(Execution, Suite, Project).join(Suite, Suite.id == Execution.suite_id)
                         .join(Project, Project.id == Suite.project_id)
                         .order_by(Execution.started_at.desc()).limit(limit)).all()
        by_exec: dict[str, dict[str, int]] = {ex.id: {} for ex, _, _ in rows}
        if by_exec:
            for eid, status, n in s.execute(select(CaseResult.execution_id, CaseResult.status, func.count())
                                            .where(CaseResult.execution_id.in_(by_exec)).group_by(CaseResult.execution_id, CaseResult.status)):
                by_exec[eid][status] = n
        return [{"id": ex.id, "suite_id": ex.suite_id, "suite": su.name, "project": pr.name,
                 "status": ex.status, "headed": ex.headed, "started_at": ex.started_at.isoformat(), "counts": by_exec[ex.id]}
                for ex, su, pr in rows]


def case_history(case_id: str, limit: int = 10) -> list[dict]:
    with Session(engine()) as s:
        rows = s.execute(select(CaseResult, Execution).join(Execution, Execution.id == CaseResult.execution_id)
                         .where(CaseResult.case_id == case_id).order_by(Execution.started_at.desc()).limit(limit)).all()
        return [{"execution_id": ex.id, "status": r.status, "duration_ms": r.duration_ms,
                 "started_at": ex.started_at.isoformat()} for r, ex in rows]


def _mk_steps(steps: list[dict]) -> list[TestStep]:
    return [TestStep(position=i, source_row=0, action=st["action"], raw_action=st.get("raw_action"), target=st.get("target", ""),
                     value=st.get("value", ""), description=st.get("description", ""), implemented=st["implemented"])
            for i, st in enumerate(steps, 1)]


def add_case(suite_id: str | None, project_name: str, base_url: str, suite_name: str, code: str, name: str,
             steps: list[dict], expected: str = "") -> dict | None:
    """Tambah test case ke suite yang ada, atau ke suite baru (project dibuat/dipakai ulang). None bila suite_id tidak ada;
    ValueError bila kode sudah dipakai di suite itu."""
    with Session(engine()) as s, s.begin():
        if suite_id:
            su = s.get(Suite, suite_id)
            if su is None:
                return None
        else:
            proj = s.scalar(select(Project).where(Project.name == project_name))
            if proj is None:
                proj = Project(name=project_name, base_url=base_url)
                s.add(proj)
            elif base_url and not proj.base_url:
                proj.base_url = base_url
            su = Suite(name=suite_name, source_file="recorder")
            proj.suites.append(su)
            s.flush()
        if any(c.code == code for c in su.cases):
            raise ValueError(f"kode '{code}' sudah ada di suite ini")
        tc = TestCase(position=len(su.cases) + 1, code=code, name=name, expected=expected, meta={}, steps=_mk_steps(steps))
        su.cases.append(tc)
        s.flush()
        return {"suite_id": su.id, "case_id": tc.id}


def list_flows() -> list[dict]:
    with Session(engine()) as s:
        return [{"id": f.id, "name": f.name, "steps": f.steps} for f in s.scalars(select(Flow).order_by(Flow.name))]


def save_flow(name: str, steps: list[dict]) -> str:
    """Simpan/timpa flow bernama. steps: [{action, target, value, description}]."""
    with Session(engine()) as s, s.begin():
        f = s.scalar(select(Flow).where(Flow.name == name))
        if f is None:
            f = Flow(name=name)
            s.add(f)
        f.steps = steps
        s.flush()
        return f.id


def delete_flow(flow_id: str) -> bool:
    with Session(engine()) as s, s.begin():
        f = s.get(Flow, flow_id)
        if f is None:
            return False
        s.delete(f)
        return True


def visual_actual(execution_id: str, step_id: str) -> tuple[str, str] | None:
    """(nama baseline, path relatif gambar actual) dari bukti visual sebuah step, atau None."""
    with Session(engine()) as s:
        e = s.scalar(select(Evidence).where(Evidence.execution_id == execution_id, Evidence.step_id == step_id,
                                            Evidence.kind == "visual_actual"))
        return (e.note, e.path) if e else None


def overview() -> dict:
    """Angka ringkas untuk halaman Ringkasan UAT. Case 'siap' = punya step dan semua step sudah punya aksi yang dikenal."""
    with Session(engine()) as s:
        n = lambda q: s.scalar(q) or 0  # noqa: E731
        cases = n(select(func.count()).select_from(TestCase))
        has_step = exists().where(TestStep.case_id == TestCase.id)
        has_todo = exists().where(TestStep.case_id == TestCase.id, TestStep.implemented.is_(False))
        ready = n(select(func.count()).select_from(TestCase).where(has_step, ~has_todo))
        last = s.scalar(select(Execution).where(Execution.status != "running").order_by(Execution.started_at.desc()).limit(1))
        last_d = None
        if last:
            counts: dict[str, int] = {}
            for r in s.scalars(select(CaseResult).where(CaseResult.execution_id == last.id)):
                counts[r.status] = counts.get(r.status, 0) + 1
            ran = counts.get("PASSED", 0) + counts.get("FAILED", 0)
            last_d = {"id": last.id, "status": last.status, "started_at": last.started_at.isoformat(), "counts": counts,
                      "pass_rate": round(counts.get("PASSED", 0) / ran * 100, 1) if ran else None,
                      "suite": s.get(Suite, last.suite_id).name}
        return {"projects": n(select(func.count()).select_from(Project)), "suites": n(select(func.count()).select_from(Suite)),
                "cases": cases, "ready": ready, "todo": cases - ready, "executions": n(select(func.count()).select_from(Execution)),
                "last": last_d}
