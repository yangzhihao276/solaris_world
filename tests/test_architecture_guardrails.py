"""离线架构守护，防止新增卡带、事件或迁移时突破 M1 契约。

静态检查读取仓库的源码和契约，不导入任何业务卡带。运行时检查只在
pytest 临时目录运行真实迁移，验证实际生效的表和外键约束。
"""

import ast
from pathlib import Path
import re
import tomllib

import pytest

from kernel import contracts
from kernel.database import WorldDatabase


ROOT = Path(__file__).resolve().parents[1]
RETAINED_TABLES = {"snapshots", "compiler_drafts", "proactive_logs", "module_kv", "player_profile"}
HOST_PATH = re.compile(
    r"(?<![\w:/\\])(?:[A-Za-z]:[/\\][^/\\\s]|"
    r"(?:\\\\|//)[\w.-]+[/\\][\w.-]+|file://(?:/|[\w.-]+/)|"
    r"/(?:Users|home|root|mnt|media|tmp|var|etc|opt|srv|usr|private|workspace|Volumes)(?:/|$))",
    re.IGNORECASE,
)

# 独立于生产映射列出载荷类，避免事件名集合一致却交换了两个载荷类。
EXPECTED_EVENTS = {
    "WORLD_BOOTED": ("world.booted", "WorldBootedPayload"),
    "WORLD_TICK_BEFORE": ("world.tick.before", "WorldTickBeforePayload"),
    "WORLD_SCENE_FRAMED": ("world.scene.framed", "WorldSceneFramedPayload"),
    "WORLD_SCENE_PLAYED": ("world.scene.played", "WorldScenePlayedPayload"),
    "WORLD_EVENT_COMMITTED": ("world.event.committed", "WorldEventCommittedPayload"),
    "WORLD_PROACTIVE_REQUESTED": ("world.proactive.requested", "WorldProactiveRequestedPayload"),
    "WORLD_MEDIA_REQUESTED": ("world.media.requested", "WorldMediaRequestedPayload"),
    "WORLD_DAY_ENDED": ("world.day.ended", "WorldDayEndedPayload"),
    "CHAT_BEFORE_LLM": ("chat.before_llm", "ChatBeforeLLMPayload"),
    "CHAT_IDLE_SUMMARY": ("chat.idle_summary", "ChatIdleSummaryPayload"),
    "CHARACTER_MOVED": ("character.moved", "CharacterMovedPayload"),
    "RELATION_CHANGED": ("relation.changed", "RelationChangedPayload"),
}


def _sources(root, *entries):
    """递归解析 Python 文件，保留相对路径以便定位 CI 中的违规位置。"""
    for entry in entries:
        source = root / entry
        for path in ([source] if source.suffix == ".py" else sorted(source.rglob("*.py"))):
            relative = path.relative_to(root)
            yield relative, ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(relative))


def _imports(node, package):
    """将绝对及相对导入拆成路径段，保留 from-import 的目标名称。"""
    if isinstance(node, ast.Import):
        for alias in node.names:
            yield tuple(alias.name.split("."))
    elif isinstance(node, ast.ImportFrom):
        prefix = package[:len(package) - node.level + 1] if node.level else ()
        base = (*prefix, *((node.module or "").split(".") if node.module else ()))
        for alias in node.names:
            yield (*base, alias.name)


def _cross_module_imports(root):
    """以 modules 下的首级目录或文件为卡带边界，允许同卡带内部协作。"""
    sources = list(_sources(root, "modules"))
    owners = {path.parts[1].removesuffix(".py") for path, _ in sources}
    owners -= {"__init__", "base"}
    violations = []
    for path, tree in sources:
        owner = path.parts[1].removesuffix(".py")
        if owner not in owners:
            continue
        for node in ast.walk(tree):
            for imported in _imports(node, path.parts[:-1]):
                # 宿主可能给 modules 加插件包前缀，离线导入则从 modules 开始。
                if "modules" not in imported:
                    continue
                relative = imported[imported.index("modules") + 1:]
                if relative and (relative[0] in owners - {owner} or relative[0] == "*"):
                    violations.append((path.as_posix(), node.lineno, ".".join(imported)))
    return violations


def _starter_role_ids():
    """从架构目录树的首发角色 JSON 清单提取 ID，M1 尚不依赖世界包落地。"""
    architecture = (ROOT / "docs/arch/01_ARCHITECTURE.md").read_text(encoding="utf-8")
    tree = architecture.split("── characters/", 1)[1].split("── arcs/", 1)[0]
    ids = set(re.findall(r"── ([a-z][a-z0-9_]+)\.json\b", tree))
    assert len(ids) == 6, "架构文档的首发角色列表应包含六个唯一 ID"
    return ids


def _hardcoded_literals(tree, role_ids):
    """扫描字符串和字节字面量，连 f-string 的固定部分也纳入检查。"""
    role_pattern = re.compile(r"(?<![\w-])(?:" + "|".join(sorted(map(re.escape, role_ids))) + r")(?![\w-])")
    violations = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant):
            continue
        value = node.value
        if isinstance(value, bytes):
            value = value.decode("utf-8", errors="replace")
        if isinstance(value, str):
            if role_pattern.search(value):
                violations.append((node.lineno, "首发角色 ID"))
            if HOST_PATH.search(value):
                violations.append((node.lineno, "主机绝对路径"))
    return violations


def test_cartridges_do_not_import_each_other():
    """在真实目录检查所有现有及未来卡带的横向静态依赖。"""
    assert _cross_module_imports(ROOT) == []


def test_cartridge_guard_detects_absolute_and_relative_imports(tmp_path):
    """在临时目录同时放入允许和禁止的导入，证明空业务树不会让守护形同虚设。"""
    modules = tmp_path / "modules"
    cartridge = modules / "first"
    cartridge.mkdir(parents=True)
    (modules / "base.py").write_text("", encoding="utf-8")
    (modules / "second.py").write_text("CODE = 2\n", encoding="utf-8")
    (cartridge / "__init__.py").write_text(
        "from kernel.models import WorldState\n"
        "from ..base import WorldModule\n"
        "from . import helpers\n"
        "import plugin.modules.second as other\n"
        "from .. import second\n"
        "from modules.second import CODE\n",
        encoding="utf-8",
    )
    (cartridge / "helpers.py").write_text("CODE = 1\n", encoding="utf-8")

    # 核对具体文件、行号及目标，确保只拒绝跨卡带的三条导入。
    assert _cross_module_imports(tmp_path) == [
        ("modules/first/__init__.py", 4, "plugin.modules.second"),
        ("modules/first/__init__.py", 5, "modules.second"),
        ("modules/first/__init__.py", 6, "modules.second.CODE"),
    ]


def test_production_has_no_hardcoded_roles_or_host_paths():
    """生产入口和两处生产包共用同一字面量规则，测试和文档在扫描范围之外。"""
    role_ids = _starter_role_ids()
    violations = [
        (path.as_posix(), line, kind)
        for path, tree in _sources(ROOT, "main.py", "kernel", "modules")
        for line, kind in _hardcoded_literals(tree, role_ids)
    ]
    assert violations == []


def test_literal_guard_distinguishes_host_paths_from_routes():
    """核对盘符、UNC、用户目录和 URL 的边界，不把普通短路由误判成主机路径。"""
    role = sorted(_starter_role_ids())[0]
    literals = [role, r"C:\data\world.db", r"\\server\share", "/Users/sample/data",
                "/home/sample/data", "console/status", "https://example.invalid/home/data"]
    tree = ast.parse("\n".join(f"value = {value!r}" for value in literals))
    assert sorted(_hardcoded_literals(tree, {role})) == [
        (1, "首发角色 ID"), *((line, "主机绝对路径") for line in range(2, 6)),
    ]


def _assignments(body):
    """遍历同一作用域的简单赋值，保留重复定义以便发现被 Python 覆盖的项。"""
    for node in body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            yield node.target.id, node.value
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    yield target.id, node.value


def test_event_names_and_payload_models_match_static_and_runtime():
    """同时核对原始 AST 键值对与实际导出，排除覆盖、孤立映射或载荷串接。"""
    tree = ast.parse((ROOT / "kernel/contracts.py").read_text(encoding="utf-8"))
    names_class, = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "EventNames"]
    definitions = [(name, ast.literal_eval(value)) for name, value in _assignments(names_class.body)
                   if name.isupper()]
    expected_names = {name: event for name, (event, _) in EXPECTED_EVENTS.items()}
    assert len(definitions) == len(dict(definitions)) == len({value for _, value in definitions}) == 12
    assert dict(definitions) == expected_names

    mapping, = [value for name, value in _assignments(tree.body) if name == "PAYLOAD_MODELS"]
    if isinstance(mapping, ast.Call):
        assert isinstance(mapping.func, ast.Name) and mapping.func.id == "MappingProxyType"
        mapping, = mapping.args
    assert isinstance(mapping, ast.Dict)
    assert len(mapping.keys) == 12
    pairs = []
    for key, value in zip(mapping.keys, mapping.values, strict=True):
        assert isinstance(key, ast.Attribute) and isinstance(key.value, ast.Name)
        assert key.value.id == "EventNames" and isinstance(value, ast.Name)
        pairs.append((key.attr, value.id))
    assert len(dict(pairs)) == 12
    assert dict(pairs) == {name: model for name, (_, model) in EXPECTED_EVENTS.items()}

    runtime_names = {name: value for name, value in vars(contracts.EventNames).items() if name.isupper()}
    assert runtime_names == expected_names
    assert contracts.PAYLOAD_MODELS == {
        event: getattr(contracts, model) for event, model in EXPECTED_EVENTS.values()
    }


def test_core_requirements_and_migration_package_data():
    """运行依赖仅保留冻结的两项，并确保 SQL 迁移随 Python 包安装。"""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    requirements = [
        line.split("#", 1)[0].strip()
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    ]
    expected = ["aiohttp", "pydantic>=2.0"]
    assert sorted(project["project"]["dependencies"]) == expected
    assert sorted(filter(None, requirements)) == expected
    assert "migrations/*.sql" in project["tool"]["setuptools"]["package-data"]["kernel"]
    assert (ROOT / "kernel/migrations/001_init.sql").is_file()


def test_sqlite_uses_standard_driver_and_explicit_statements():
    """静态拒绝第三方 SQLite 驱动和可隐式提交事务的 executescript 调用。"""
    violations = []
    for path, tree in _sources(ROOT, "kernel", "modules"):
        for node in ast.walk(tree):
            imported = any(parts[0] == "aiosqlite" for parts in _imports(node, path.parts[:-1]))
            if imported:
                violations.append((path.as_posix(), node.lineno, "aiosqlite"))
            if isinstance(node, ast.Call):
                target = node.func
                if ((isinstance(target, ast.Attribute) and target.attr == "executescript")
                        or (isinstance(target, ast.Name) and target.id == "executescript")):
                    violations.append((path.as_posix(), node.lineno, "executescript"))
    assert violations == []


@pytest.mark.asyncio
async def test_migration_has_19_application_tables_and_no_retained_foreign_keys(tmp_path):
    """实际迁移后检查 SQLite schema，剔除 SQLite 自己创建的内部表。"""
    database = WorldDatabase(tmp_path)
    try:
        await database.initialize()
        # 外键检查由真实数据库连接启用。表定义也从该连接读取。
        def inspect(connection):
            tables = {row[0] for row in connection.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' AND substr(name, 1, 7) <> 'sqlite_'"
            )}
            foreign_keys = {
                table: list(connection.execute("SELECT * FROM pragma_foreign_key_list(?)", (table,)))
                for table in RETAINED_TABLES
            }
            return tables, foreign_keys, connection.execute("PRAGMA foreign_keys").fetchone()[0]

        tables, foreign_keys, enabled = await database._run(inspect)
        assert len(tables) == 19
        assert RETAINED_TABLES | {"schema_migrations", "npc_movement_intents", "journeys"} <= tables
        assert enabled == 1
        assert foreign_keys == {table: [] for table in RETAINED_TABLES}
    finally:
        await database.close()

@pytest.mark.asyncio
async def test_migrated_explicit_index_definitions(tmp_path):
    """核对真实数据库中显式索引的表、键列次序与方向；跳过 SQLite 自动附加的行号列。"""
    expected = {
        "idx_loc_region": ("locations", "region_id ASC, id ASC"),
        "idx_char_loc": ("characters", "current_location_id ASC"),
        "idx_char_tier": ("characters", "active_tier ASC"),
        "idx_rel_target": ("relations", "target_id ASC, source_id ASC"),
        "idx_evt_time": ("events", "world_time_iso DESC, tick_id DESC, id DESC"),
        "idx_evt_milestone": ("events", "is_milestone ASC, world_time_iso DESC, tick_id DESC, id DESC"),
        "idx_ep_char": ("event_participants", "character_id ASC, event_id ASC"),
        "idx_arc_status": ("story_arcs", "status ASC"),
        "idx_diary_char_date": ("secret_diaries", "character_id ASC, world_date DESC, created_at DESC, id DESC"),
        "idx_todo_active": ("todos", "status ASC, character_id ASC, created_at DESC"),
        "idx_snap_time": ("snapshots", "created_at_iso DESC, id DESC"),
        "idx_snap_auto_time": ("snapshots", "is_auto ASC, created_at_iso DESC, id DESC"),
        "idx_draft_status": ("compiler_drafts", "status ASC, created_at_iso DESC, id DESC"),
        "idx_proactive_char_wall": ("proactive_logs", "character_id ASC, wall_date ASC, sent_at_iso ASC"),
        "idx_proactive_kind_wall": ("proactive_logs", "kind ASC, wall_date ASC, status ASC"),
        "idx_journey_actor_time": ("journeys", "actor_id ASC, departed_at DESC, journey_id DESC"),
        "idx_journey_status_eta": ("journeys", "status ASC, eta_at ASC, journey_id ASC"),
        "idx_npc_movement_pending": ("npc_movement_intents", "created_at ASC, character_id ASC"),
    }

    def inspect(connection):
        indexes = {}
        for name, table in connection.execute("SELECT name, tbl_name FROM sqlite_schema WHERE type='index' AND sql IS NOT NULL"):
            columns = connection.execute(
                'SELECT name, "desc" FROM pragma_index_xinfo(?) WHERE "key" = 1 ORDER BY seqno', (name,)
            )
            keys = [f"{column} {'DESC' if descending else 'ASC'}" for column, descending in columns]
            indexes[name] = (table, ", ".join(keys))
        return indexes

    database = WorldDatabase(tmp_path)
    try:
        await database.initialize()
        assert await database._run(inspect) == expected
    finally:
        await database.close()
