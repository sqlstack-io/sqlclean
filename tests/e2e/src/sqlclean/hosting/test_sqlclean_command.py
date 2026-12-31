"""End-to-end tests for the sqlclean command on temporary projects."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests.e2e.src.sqlclean.hosting._test_types import (
    CacheTestCase,
    CallDepthFormatTestCase,
    CallDepthTestCase,
    CheckTestCase,
    DepthAcceptedTestCase,
    DepthRefusedTestCase,
    IdempotencyTestCase,
    ManyFilesTestCase,
    RewriteTestCase,
    SarifTestCase,
    SkillsTestCase,
    SummaryTestCase,
)
from tests.e2e.src.sqlclean.hosting.helpers import nested_calls, run, union_all, write_project
from tests.integration.src.sqlclean.rule_testing.helpers import SAMPLE_RULES

DUCKDB: str = 'dialect = "duckdb"\n'
MYSQL_FILES: str = DUCKDB + '[[dialects]]\npaths = ["mysql/**"]\ndialect = "mysql"\n'
CROSS_JOIN_ONLY: str = DUCKDB + '[rules]\nselect = ["SQLCLEAN038"]\n'
SNOWFLAKE_CROSS_JOIN_ONLY: str = 'dialect = "snowflake"\n[rules]\nselect = ["SQLCLEAN038"]\n'
CUSTOM: str = (
    DUCKDB + '[rules]\nselect = ["XSQLCLEANNAME", "XSQLCLEANSTYLE"]\ncustom = ["sql_rules"]\n'
)
CROSS_JOIN_EXCEPTIONS: str = (
    CROSS_JOIN_ONLY
    + '[[rules.rule_exceptions]]\nrule = "SQLCLEAN038"\npath = "models/q.sql"\nrelation = "b"\n'
    + 'reason = "Every pair is needed."\n'
    + '[[rules.rule_exceptions]]\nrule = "SQLCLEAN038"\npath = "models/q.sql"\nrelation = "z"\n'
    + 'reason = "Removed join."\n'
)
NULL_AND_COMMA: str = "select a.id from a, b where a.x = null\n"
# SQLCLEAN001 is a default Rule; SQLCLEAN034 and SQLCLEAN050 are opt-in.
DEFAULT_AND_OPT_IN: str = "insert into orders select a.id from a where a.x = null\n"
CHECK_NOTHING: str = '[rules]\nselect = ["SQLCLEAN038"]\n'
CEILING_NOTE: str = (
    "The maximum is 512. The statement and every expression around the calls also count toward"
    " that limit, so at 512 a bare SELECT can nest at most 511 calls, and fewer fit inside an"
    " alias, comparison or CTE."
)
CEILING_REFUSAL: str = "value 513 exceeds configured limit 512"
LIMIT_64_REFUSAL: str = (
    "value 65 exceeds configured limit 64; raise max_function_call_depth, up to 512"
)
DATABRICKS: str = 'dialect = "databricks"\n'
HELD_ONLY: str = "ALTER TABLE   t ALTER COLUMN i SET DEFAULT 10;\n"
HELD_AND_FIXABLE: str = (
    "select a  from t where b = NULL;\n\n"
    "ALTER TABLE   integers ALTER COLUMN i SET DEFAULT 10;\n"
    "INSERT OVERWRITE DIRECTORY 'x'  SELECT   a FROM t WHERE b = NULL;\n"
)
DEFAULT_LIMIT_REFUSAL: str = "value 257 exceeds configured limit 256; raise max_function_call_depth"


@pytest.mark.parametrize(
    "test_case",
    [
        CheckTestCase(
            description="a clean file passes",
            config=CROSS_JOIN_ONLY,
            files={"models/q.sql": "SELECT a.id FROM a\n"},
            arguments=(),
            expected_exit=0,
            expected_codes=(),
        ),
        CheckTestCase(
            description="selected Rules report in file order",
            config=DUCKDB,
            files={"models/q.sql": NULL_AND_COMMA},
            arguments=("--select", "SQLCLEAN001,SQLCLEAN002"),
            expected_exit=1,
            expected_codes=("SQLCLEAN002", "SQLCLEAN001"),
        ),
        CheckTestCase(
            description="without a selection only the default Rules run",
            config=DUCKDB,
            files={"models/q.sql": DEFAULT_AND_OPT_IN},
            arguments=(),
            expected_exit=1,
            expected_codes=("SQLCLEAN001",),
        ),
        CheckTestCase(
            description="the SQLCLEAN family selects every built-in Rule, opt-in ones too",
            config=DUCKDB,
            files={"models/q.sql": DEFAULT_AND_OPT_IN},
            arguments=("--select", "SQLCLEAN"),
            expected_exit=1,
            expected_codes=("SQLCLEAN050", "SQLCLEAN034", "SQLCLEAN001"),
        ),
        CheckTestCase(
            description="an exact code selects only that Rule",
            config=DUCKDB,
            files={"models/q.sql": DEFAULT_AND_OPT_IN},
            arguments=("--select", "SQLCLEAN050"),
            expected_exit=1,
            expected_codes=("SQLCLEAN050",),
        ),
        CheckTestCase(
            description="an ignored Rule is skipped",
            config=DUCKDB,
            files={"models/q.sql": NULL_AND_COMMA},
            arguments=("--select", "SQLCLEAN001,SQLCLEAN002", "--ignore", "SQLCLEAN002"),
            expected_exit=1,
            expected_codes=("SQLCLEAN001",),
        ),
        CheckTestCase(
            description="an exception hides its finding and an unmatched one is stale",
            config=CROSS_JOIN_EXCEPTIONS,
            files={"models/q.sql": "SELECT a.id FROM a CROSS JOIN b\n"},
            arguments=(),
            expected_exit=1,
            expected_codes=(),
            expected_stale=("z",),
        ),
        CheckTestCase(
            description="a bare --config file name is read from the working directory",
            config=DUCKDB,
            files={
                "strict.toml": CROSS_JOIN_ONLY,
                "models/q.sql": "SELECT a.id FROM a CROSS JOIN b\n",
            },
            arguments=("--config", "strict.toml"),
            expected_exit=1,
            expected_codes=("SQLCLEAN038",),
        ),
        CheckTestCase(
            description="lint is check by another name",
            config=CROSS_JOIN_ONLY,
            files={"models/q.sql": "SELECT a.id FROM a CROSS JOIN b\n"},
            arguments=(),
            command="lint",
            expected_exit=1,
            expected_codes=("SQLCLEAN038",),
        ),
        CheckTestCase(
            description="a dialect SQLBabel does not parse is a notice that never fails the check",
            config=MYSQL_FILES,
            files={
                "mysql/q.sql": "select a.id from a where a.x = null\n",
                "models/q.sql": "SELECT 1\n",
            },
            arguments=(),
            expected_exit=0,
            expected_codes=(),
            expected_unavailable=("mysql/q.sql",),
        ),
        CheckTestCase(
            description="a Databricks form SQLBabel holds from layout is a notice that never fails the check",
            config=DATABRICKS,
            files={"models/q.sql": HELD_ONLY},
            arguments=(),
            expected_exit=0,
            expected_codes=(),
            expected_held=("models/q.sql:1:alter_column",),
        ),
        CheckTestCase(
            description="findings in a held Databricks form are reported beside the other statements'",
            config=DATABRICKS,
            files={"models/q.sql": HELD_AND_FIXABLE},
            arguments=(),
            expected_exit=1,
            expected_codes=("SQLCLEAN001", "SQLCLEAN001"),
            expected_held=(
                "models/q.sql:3:alter_column",
                "models/q.sql:4:insert_overwrite_directory_hive",
            ),
        ),
        CheckTestCase(
            description="a file saved with a byte order mark is checked as its SQL",
            config=CROSS_JOIN_ONLY,
            files={"models/q.sql": "\ufeffSELECT a.id FROM a CROSS JOIN b\n"},
            arguments=(),
            expected_exit=1,
            expected_codes=("SQLCLEAN038",),
        ),
        CheckTestCase(
            description="unparseable SQL is reported as a finding",
            config=CROSS_JOIN_ONLY,
            files={"models/q.sql": "SELECT FROM WHERE (\n"},
            arguments=(),
            expected_exit=1,
            expected_codes=("SQLCLEAN999",),
        ),
        CheckTestCase(
            description="custom Rules run with their configured options",
            config=CUSTOM + '[rules.rule_options.XSQLCLEANNAME001]\nprefixes = ["stg_"]\n',
            files={
                "sql_rules/naming.py": SAMPLE_RULES,
                "models/q.sql": "SELECT COUNT(1) AS n FROM stg_orders JOIN tmp_x ON TRUE\n",
            },
            arguments=(),
            expected_exit=1,
            expected_codes=("XSQLCLEANSTYLE001", "XSQLCLEANNAME001"),
        ),
    ],
    ids=lambda case: case.description,
)
def test_given_project_when_checking_then_reports_findings_and_exit_status(
    tmp_path: Path, test_case: CheckTestCase
) -> None:
    write_project(tmp_path, config=test_case.config, files=test_case.files)

    completed: subprocess.CompletedProcess[str] = run(
        tmp_path, test_case.command, "--output-format", "json", *test_case.arguments, environment={}
    )
    report: dict[str, list[dict[str, object]]] = json.loads(completed.stdout)

    assert completed.returncode == test_case.expected_exit, completed.stderr
    assert tuple(finding["code"] for finding in report["findings"]) == test_case.expected_codes
    assert (
        tuple(stale["relation"] for stale in report["stale_exceptions"]) == test_case.expected_stale
    )
    assert tuple(file["path"] for file in report["unavailable"]) == test_case.expected_unavailable
    assert (
        tuple(f"{held['path']}:{held['line']}:{held['form']}" for held in report["held"])
        == test_case.expected_held
    )


@pytest.mark.parametrize(
    "test_case",
    [
        CallDepthTestCase(
            description="the default limit refuses 300 nested calls and names the key that raises it",
            config=SNOWFLAKE_CROSS_JOIN_ONLY,
            expected_codes=("SQLCLEAN999",),
            expected_message="raise max_function_call_depth, up to 512",
        ),
        CallDepthTestCase(
            description="max_function_call_depth in sqlclean.toml lets 300 nested calls parse",
            config="max_function_call_depth = 300\n" + SNOWFLAKE_CROSS_JOIN_ONLY,
            expected_codes=(),
            expected_message="",
        ),
        CallDepthTestCase(
            description="custom Rules read 300 nested calls under max_function_call_depth = 300",
            config="max_function_call_depth = 300\n" + CUSTOM,
            expected_codes=("XSQLCLEANNAME001",),
            expected_message="forbidden prefix",
            relation="tmp_a",
            files={"sql_rules/naming.py": SAMPLE_RULES},
        ),
    ],
    ids=lambda case: case.description,
)
def test_given_deeply_nested_calls_when_checking_then_the_configured_depth_bounds_parsing(
    tmp_path: Path, test_case: CallDepthTestCase
) -> None:
    nested: str = "lower(" * 300 + "name" + ")" * 300
    write_project(
        tmp_path,
        config=test_case.config,
        files={
            "models/q.sql": f"SELECT {nested} AS n FROM {test_case.relation}\n",
            **test_case.files,
        },
    )

    completed: subprocess.CompletedProcess[str] = run(
        tmp_path, "check", "--output-format", "json", environment={}
    )
    assert completed.returncode in (0, 1), completed.stderr
    findings: list[dict[str, object]] = json.loads(completed.stdout)["findings"]

    assert tuple(finding["code"] for finding in findings) == test_case.expected_codes, findings
    assert all(test_case.expected_message in str(finding["message"]) for finding in findings)


@pytest.mark.parametrize(
    "test_case",
    [
        DepthAcceptedTestCase(
            description="databricks: a limit of 64 reads 64 nested calls",
            config='max_function_call_depth = 64\ndialect = "databricks"\n' + CHECK_NOTHING,
            sql=f"select {nested_calls(64)} as n from a\n",
            expected_codes=(),
        ),
        DepthAcceptedTestCase(
            description="databricks: at 512 a bare select reads 511 nested calls",
            config='max_function_call_depth = 512\ndialect = "databricks"\n' + CHECK_NOTHING,
            sql=f"select {nested_calls(511)}\n",
            expected_codes=(),
        ),
        DepthAcceptedTestCase(
            description="bigquery: a limit of 64 reads 64 nested calls",
            config='max_function_call_depth = 64\ndialect = "bigquery"\n' + CHECK_NOTHING,
            sql=f"select {nested_calls(64)} as n from a\n",
            expected_codes=(),
        ),
        DepthAcceptedTestCase(
            description="bigquery: at 512 a bare select reads 511 nested calls",
            config='max_function_call_depth = 512\ndialect = "bigquery"\n' + CHECK_NOTHING,
            sql=f"select {nested_calls(511)}\n",
            expected_codes=(),
        ),
        DepthAcceptedTestCase(
            description="postgres: a limit of 64 reads 64 nested calls",
            config='max_function_call_depth = 64\ndialect = "postgres"\n' + CHECK_NOTHING,
            sql=f"select {nested_calls(64)} as n from a\n",
            expected_codes=(),
        ),
        DepthAcceptedTestCase(
            description="postgres: at 512 a bare select reads 511 nested calls",
            config='max_function_call_depth = 512\ndialect = "postgres"\n' + CHECK_NOTHING,
            sql=f"select {nested_calls(511)}\n",
            expected_codes=(),
        ),
    ],
    ids=lambda case: case.description,
)
def test_given_sql_nested_up_to_a_limit_when_checking_and_formatting_then_it_is_read(
    tmp_path: Path, test_case: DepthAcceptedTestCase
) -> None:
    write_project(tmp_path, config=test_case.config, files={"models/q.sql": test_case.sql})

    checked: subprocess.CompletedProcess[str] = run(
        tmp_path, "check", "--output-format", "json", environment={}
    )
    formatted: subprocess.CompletedProcess[str] = run(tmp_path, "format", environment={})
    text: str = (tmp_path / "models/q.sql").read_text(encoding="utf-8")
    findings: list[dict[str, object]] = json.loads(checked.stdout)["findings"]

    assert tuple(finding["code"] for finding in findings) == test_case.expected_codes, findings
    assert formatted.returncode == 0, formatted.stderr
    assert text != test_case.sql


@pytest.mark.parametrize(
    "test_case",
    [
        DepthRefusedTestCase(
            description="databricks: a limit of 64 refuses 65 nested calls and names the key",
            config='max_function_call_depth = 64\ndialect = "databricks"\n' + CHECK_NOTHING,
            sql=f"select {nested_calls(65)} as n from a\n",
            expected_message=LIMIT_64_REFUSAL,
            expected_ceiling_notes=0,
        ),
        DepthRefusedTestCase(
            description="databricks: the default limit refuses 257 nested calls",
            config='dialect = "databricks"\n' + CHECK_NOTHING,
            sql=f"select {nested_calls(257)} as n from a\n",
            expected_message=DEFAULT_LIMIT_REFUSAL,
            expected_ceiling_notes=0,
        ),
        DepthRefusedTestCase(
            description="databricks: at 512 a bare select of 512 nested calls explains the ceiling",
            config='max_function_call_depth = 512\ndialect = "databricks"\n' + CHECK_NOTHING,
            sql=f"select {nested_calls(512)}\n",
            expected_message=CEILING_REFUSAL + ". " + CEILING_NOTE,
            expected_ceiling_notes=1,
        ),
        DepthRefusedTestCase(
            description="databricks: 600 union all operands are refused without the ceiling note",
            config='max_function_call_depth = 512\ndialect = "databricks"\n' + CHECK_NOTHING,
            sql=union_all(600) + "\n",
            expected_message=CEILING_REFUSAL,
            expected_ceiling_notes=0,
        ),
        DepthRefusedTestCase(
            description="bigquery: a limit of 64 refuses 65 nested calls and names the key",
            config='max_function_call_depth = 64\ndialect = "bigquery"\n' + CHECK_NOTHING,
            sql=f"select {nested_calls(65)} as n from a\n",
            expected_message=LIMIT_64_REFUSAL,
            expected_ceiling_notes=0,
        ),
        DepthRefusedTestCase(
            description="bigquery: the default limit refuses 257 nested calls",
            config='dialect = "bigquery"\n' + CHECK_NOTHING,
            sql=f"select {nested_calls(257)} as n from a\n",
            expected_message=DEFAULT_LIMIT_REFUSAL,
            expected_ceiling_notes=0,
        ),
        DepthRefusedTestCase(
            description="bigquery: at 512 a bare select of 512 nested calls explains the ceiling",
            config='max_function_call_depth = 512\ndialect = "bigquery"\n' + CHECK_NOTHING,
            sql=f"select {nested_calls(512)}\n",
            expected_message=CEILING_REFUSAL + ". " + CEILING_NOTE,
            expected_ceiling_notes=1,
        ),
        DepthRefusedTestCase(
            description="bigquery: 600 union all operands are refused without the ceiling note",
            config='max_function_call_depth = 512\ndialect = "bigquery"\n' + CHECK_NOTHING,
            sql=union_all(600) + "\n",
            expected_message=CEILING_REFUSAL,
            expected_ceiling_notes=0,
        ),
        DepthRefusedTestCase(
            description="postgres: a limit of 64 refuses 65 nested calls and names the key",
            config='max_function_call_depth = 64\ndialect = "postgres"\n' + CHECK_NOTHING,
            sql=f"select {nested_calls(65)} as n from a\n",
            expected_message=LIMIT_64_REFUSAL,
            expected_ceiling_notes=0,
        ),
        DepthRefusedTestCase(
            description="postgres: the default limit refuses 257 nested calls",
            config='dialect = "postgres"\n' + CHECK_NOTHING,
            sql=f"select {nested_calls(257)} as n from a\n",
            expected_message=DEFAULT_LIMIT_REFUSAL,
            expected_ceiling_notes=0,
        ),
        DepthRefusedTestCase(
            description="postgres: at 512 a bare select of 512 nested calls explains the ceiling",
            config='max_function_call_depth = 512\ndialect = "postgres"\n' + CHECK_NOTHING,
            sql=f"select {nested_calls(512)}\n",
            expected_message=CEILING_REFUSAL + ". " + CEILING_NOTE,
            expected_ceiling_notes=1,
        ),
        DepthRefusedTestCase(
            description="postgres: 600 union all operands are refused without the ceiling note",
            config='max_function_call_depth = 512\ndialect = "postgres"\n' + CHECK_NOTHING,
            sql=union_all(600) + "\n",
            expected_message=CEILING_REFUSAL,
            expected_ceiling_notes=0,
        ),
    ],
    ids=lambda case: case.description,
)
def test_given_sql_nested_past_a_limit_when_checking_and_formatting_then_it_is_refused_as_written(
    tmp_path: Path, test_case: DepthRefusedTestCase
) -> None:
    write_project(tmp_path, config=test_case.config, files={"models/q.sql": test_case.sql})

    checked: subprocess.CompletedProcess[str] = run(
        tmp_path, "check", "--output-format", "json", environment={}
    )
    findings: list[dict[str, object]] = json.loads(checked.stdout)["findings"]
    formatted: subprocess.CompletedProcess[str] = run(tmp_path, "format", environment={})
    text: str = (tmp_path / "models/q.sql").read_text(encoding="utf-8")
    message: str = " ".join(str(finding["message"]) for finding in findings)

    assert [finding["code"] for finding in findings] == ["SQLCLEAN999"], message
    assert test_case.expected_message in message
    assert message.count(CEILING_NOTE) == test_case.expected_ceiling_notes
    assert formatted.returncode == 1, formatted.stderr
    assert text == test_case.sql
    assert test_case.expected_message in formatted.stdout + formatted.stderr


@pytest.mark.parametrize(
    "test_case",
    [
        CallDepthFormatTestCase(
            description="the default limit leaves 300 nested calls as written and names the key",
            config=DUCKDB,
            expected_exits=(1, 1),
            expected_start="select lower(lower(",
            expected_message="raise max_function_call_depth, up to 512",
        ),
        CallDepthFormatTestCase(
            description="max_function_call_depth = 300 formats 300 nested calls, and they stay formatted",
            config="max_function_call_depth = 300\n" + DUCKDB,
            expected_exits=(0, 0),
            expected_start="SELECT\n    LOWER(\n        LOWER(\n",
            expected_message="",
        ),
    ],
    ids=lambda case: case.description,
)
def test_given_deeply_nested_calls_when_formatting_then_the_configured_depth_bounds_parsing(
    tmp_path: Path, test_case: CallDepthFormatTestCase
) -> None:
    nested: str = "lower(" * 300 + "name" + ")" * 300
    write_project(
        tmp_path,
        config=test_case.config,
        files={"models/q.sql": f"select {nested} as n from a\n"},
    )

    formatted: subprocess.CompletedProcess[str] = run(tmp_path, "format", environment={})
    rechecked: subprocess.CompletedProcess[str] = run(tmp_path, "format", "--check", environment={})
    text: str = (tmp_path / "models/q.sql").read_text(encoding="utf-8")

    assert (formatted.returncode, rechecked.returncode) == test_case.expected_exits, (
        formatted.stderr
    )
    assert text.startswith(test_case.expected_start), text[:200]
    assert test_case.expected_message in formatted.stdout + formatted.stderr


@pytest.mark.parametrize(
    "test_case",
    [
        RewriteTestCase(
            description="fix applies safe fixes, leaves unsafe ones and formats",
            config=DUCKDB + '[rules]\nselect = ["SQLCLEAN001", "SQLCLEAN002"]\n',
            files={"models/q.sql": NULL_AND_COMMA},
            arguments=("fix",),
            expected_exit=1,
            expected_files={
                "models/q.sql": "SELECT a.id\nFROM a\nCROSS JOIN b\nWHERE a.x = NULL\n"
            },
        ),
        RewriteTestCase(
            description="fix with unsafe fixes applies them too and then passes",
            config=DUCKDB + '[rules]\nselect = ["SQLCLEAN001", "SQLCLEAN002"]\n',
            files={"models/q.sql": NULL_AND_COMMA},
            arguments=("fix", "--unsafe-fixes"),
            expected_exit=0,
            expected_files={
                "models/q.sql": "SELECT a.id\nFROM a\nCROSS JOIN b\nWHERE a.x IS NULL\n"
            },
        ),
        RewriteTestCase(
            description="fix applies custom Rule fixes",
            config=CUSTOM,
            files={
                "sql_rules/naming.py": SAMPLE_RULES,
                "models/q.sql": "select count(1) as n from orders\n",
            },
            arguments=("fix",),
            expected_exit=0,
            expected_files={"models/q.sql": "SELECT COUNT(*) AS n\nFROM orders\n"},
        ),
        RewriteTestCase(
            description="fix --diff writes nothing",
            config=DUCKDB + '[rules]\nselect = ["SQLCLEAN002"]\n',
            files={"models/q.sql": "select a.id from a, b\n"},
            arguments=("fix", "--diff"),
            expected_exit=1,
            expected_files={"models/q.sql": "select a.id from a, b\n"},
        ),
        RewriteTestCase(
            description="format leaves a dialect it cannot format unchanged and passes",
            config=MYSQL_FILES,
            files={"mysql/q.sql": "select 1;select 2\n"},
            arguments=("format", "--check"),
            expected_exit=0,
            expected_files={"mysql/q.sql": "select 1;select 2\n"},
        ),
        RewriteTestCase(
            description="fix leaves a dialect SQLBabel does not parse unchanged and passes",
            config=MYSQL_FILES,
            files={"mysql/q.sql": "select a.id from a, b\n"},
            arguments=("fix",),
            expected_exit=0,
            expected_files={"mysql/q.sql": "select a.id from a, b\n"},
        ),
        RewriteTestCase(
            description="format keeps a file's byte order mark",
            config=DUCKDB,
            files={"models/q.sql": "\ufeffselect 1;select 2"},
            arguments=("format",),
            expected_exit=0,
            expected_files={"models/q.sql": "\ufeffSELECT 1;\n\nSELECT 2\n"},
        ),
        RewriteTestCase(
            description="fix keeps a file's byte order mark",
            config=DUCKDB + '[rules]\nselect = ["SQLCLEAN001", "SQLCLEAN002"]\n',
            files={"models/q.sql": "\ufeff" + NULL_AND_COMMA},
            arguments=("fix",),
            expected_exit=1,
            expected_files={
                "models/q.sql": "\ufeffSELECT a.id\nFROM a\nCROSS JOIN b\nWHERE a.x = NULL\n"
            },
        ),
        RewriteTestCase(
            description="format --check fails without writing",
            config=DUCKDB,
            files={"models/q.sql": "select 1;select 2\n"},
            arguments=("format", "--check"),
            expected_exit=1,
            expected_files={"models/q.sql": "select 1;select 2\n"},
        ),
        RewriteTestCase(
            description="format writes each statement apart with one final newline",
            config=DUCKDB,
            files={"models/q.sql": "select 1;select 2"},
            arguments=("format",),
            expected_exit=0,
            expected_files={"models/q.sql": "SELECT 1;\n\nSELECT 2\n"},
        ),
        RewriteTestCase(
            description="format indents four spaces by default",
            config=DUCKDB,
            files={"models/q.sql": "with a as (select 1 as x) select x from a\n"},
            arguments=("format",),
            expected_exit=0,
            expected_files={
                "models/q.sql": "WITH a AS (\n    SELECT 1 AS x\n)\n\nSELECT x\nFROM a\n"
            },
        ),
        RewriteTestCase(
            description="format indents by the configured width",
            config=DUCKDB + "[format]\nindent = 2\n",
            files={"models/q.sql": "with a as (select 1 as x) select x from a\n"},
            arguments=("format",),
            expected_exit=0,
            expected_files={
                "models/q.sql": "WITH a AS (\n  SELECT 1 AS x\n)\n\nSELECT x\nFROM a\n"
            },
        ),
        RewriteTestCase(
            description="format splits a T-SQL batch written without semicolons into statements",
            config='dialect = "tsql"\n',
            files={"models/q.sql": "select a from t\nupdate t set a = 2\n"},
            arguments=("format",),
            expected_exit=0,
            expected_files={"models/q.sql": "SELECT a\nFROM t\n\nUPDATE t SET a = 2\n"},
        ),
        RewriteTestCase(
            description="format lays out a T-SQL procedure's body under the mssql alias",
            config='dialect = "mssql"\n',
            files={
                "models/p.sql": (
                    "create procedure dbo.p @a int as begin set nocount on;"
                    " if @a > 1 select a from t where a = @a end\n"
                )
            },
            arguments=("format",),
            expected_exit=0,
            expected_files={
                "models/p.sql": (
                    "CREATE PROCEDURE dbo.p @a int\nAS\nBEGIN\n    SET nocount ON;\n"
                    "    IF @a > 1\n        SELECT a\n        FROM t\n        WHERE a = @a\nEND\n"
                )
            },
        ),
        RewriteTestCase(
            description="format lays out a Databricks file",
            config='dialect = "databricks"\n',
            files={"models/q.sql": "select a from t\n"},
            arguments=("format",),
            expected_exit=0,
            expected_files={"models/q.sql": "SELECT a\nFROM t\n"},
        ),
        RewriteTestCase(
            description="format keeps each statement in a held Databricks form as written",
            config=DATABRICKS,
            files={"models/q.sql": HELD_AND_FIXABLE},
            arguments=("format",),
            expected_exit=0,
            expected_files={
                "models/q.sql": (
                    "SELECT a\nFROM t\nWHERE b = NULL;\n\n"
                    "ALTER TABLE   integers ALTER COLUMN i SET DEFAULT 10;\n\n"
                    "INSERT OVERWRITE DIRECTORY 'x'  SELECT   a FROM t WHERE b = NULL;\n"
                )
            },
        ),
        RewriteTestCase(
            description="fix leaves a held Databricks form's finding unfixed and fixes the rest",
            config=DATABRICKS,
            files={"models/q.sql": HELD_AND_FIXABLE},
            arguments=("fix", "--unsafe-fixes"),
            expected_exit=1,
            expected_files={
                "models/q.sql": (
                    "SELECT a\nFROM t\nWHERE b IS NULL;\n\n"
                    "ALTER TABLE   integers ALTER COLUMN i SET DEFAULT 10;\n\n"
                    "INSERT OVERWRITE DIRECTORY 'x'  SELECT   a FROM t WHERE b = NULL;\n"
                )
            },
        ),
        RewriteTestCase(
            description="format lays out BigQuery and PostgreSQL files",
            config='dialect = "bigquery"\n[[dialects]]\npaths = ["pg/**"]\ndialect = "postgresql"\n',
            files={"models/q.sql": "select a from t\n", "pg/q.sql": "select a from t\n"},
            arguments=("format",),
            expected_exit=0,
            expected_files={"models/q.sql": "SELECT a\nFROM t\n", "pg/q.sql": "SELECT a\nFROM t\n"},
        ),
        RewriteTestCase(
            description="format reads the sqlserver alias as T-SQL",
            config='dialect = "sqlserver"\n',
            files={"models/q.sql": "select 1 select 2"},
            arguments=("format",),
            expected_exit=0,
            expected_files={"models/q.sql": "SELECT 1\n\nSELECT 2\n"},
        ),
        RewriteTestCase(
            description="format keeps the case of a SQL Server XML collection named like a type",
            config='dialect = "sqlserver"\n',
            files={"models/q.sql": "DECLARE @x xml(date);\n"},
            arguments=("format",),
            expected_exit=0,
            expected_files={"models/q.sql": "DECLARE @x XML(date);\n"},
        ),
        RewriteTestCase(
            description="format keeps the case of a SQL Server type's schema named like a type",
            config='dialect = "sqlserver"\n',
            files={"models/q.sql": "declare @q date.quantity;\n"},
            arguments=("format",),
            expected_exit=0,
            expected_files={"models/q.sql": "DECLARE @q date.quantity;\n"},
        ),
        RewriteTestCase(
            description=(
                "format lays out a SQL Server typed XML column, keeping how its type is written "
                "and its collection's name"
            ),
            config='dialect = "sqlserver"\n',
            files={"models/q.sql": "create table t (x xml(DOCUMENT dbo.[Order Details]));\n"},
            arguments=("format",),
            expected_exit=0,
            expected_files={
                "models/q.sql": "CREATE TABLE t(x xml(DOCUMENT dbo.[Order Details]));\n"
            },
        ),
        RewriteTestCase(
            description="a file of only comments keeps its final newline",
            config=DUCKDB,
            files={"models/q.sql": "-- only a comment\n"},
            arguments=("format", "--check"),
            expected_exit=0,
            expected_files={"models/q.sql": "-- only a comment\n"},
        ),
    ],
    ids=lambda case: case.description,
)
def test_given_project_when_rewriting_then_files_and_exit_status_match(
    tmp_path: Path, test_case: RewriteTestCase
) -> None:
    write_project(tmp_path, config=test_case.config, files=test_case.files)

    completed: subprocess.CompletedProcess[str] = run(
        tmp_path, *test_case.arguments, environment={}
    )
    files: dict[str, str] = {
        path: (tmp_path / path).read_text(encoding="utf-8") for path in test_case.expected_files
    }

    assert completed.returncode == test_case.expected_exit, completed.stdout + completed.stderr
    assert files == test_case.expected_files


@pytest.mark.parametrize(
    "test_case",
    [
        SummaryTestCase(
            description="a safe fix is fixable with plain fix",
            config=DUCKDB + '[rules]\nselect = ["SQLCLEAN002"]\n',
            source="select a.id from a, b\n",
            expected_summary="Found 1 problem (1 fixable with `sqlclean fix`).",
        ),
        SummaryTestCase(
            description="an unsafe fix needs --unsafe-fixes",
            config=DUCKDB + '[rules]\nselect = ["SQLCLEAN001"]\n',
            source="select a.id from a where a.x = null\n",
            expected_summary="Found 1 problem (1 fixable with `sqlclean fix --unsafe-fixes`).",
        ),
        SummaryTestCase(
            description="safe and unsafe fixes are counted apart",
            config=DUCKDB + '[rules]\nselect = ["SQLCLEAN001", "SQLCLEAN002"]\n',
            source=NULL_AND_COMMA,
            expected_summary=(
                "Found 2 problems (1 fixable with `sqlclean fix`, 1 more with `--unsafe-fixes`)."
            ),
        ),
    ],
    ids=lambda case: case.description,
)
def test_given_fixable_findings_when_checking_then_summary_counts_safe_and_unsafe_fixes(
    tmp_path: Path, test_case: SummaryTestCase
) -> None:
    write_project(tmp_path, config=test_case.config, files={"q.sql": test_case.source})

    completed: subprocess.CompletedProcess[str] = run(tmp_path, "check", environment={})

    assert completed.stdout.rstrip().splitlines()[-1] == test_case.expected_summary


@pytest.mark.parametrize(
    "test_case",
    [
        SarifTestCase(
            description="the message and remediation read as two sentences",
            config=DUCKDB + '[rules]\nselect = ["SQLCLEAN025"]\n',
            source="select a.id from a join b on a.id = b.id\n",
            expected_message="JOIN type is implicit. Write INNER JOIN explicitly.",
        ),
    ],
    ids=lambda case: case.description,
)
def test_given_findings_when_reporting_sarif_then_each_result_has_a_readable_message(
    tmp_path: Path, test_case: SarifTestCase
) -> None:
    write_project(tmp_path, config=test_case.config, files={"q.sql": test_case.source})

    completed: subprocess.CompletedProcess[str] = run(
        tmp_path, "check", "--output-format", "sarif", environment={}
    )
    results: list[dict[str, dict[str, str]]] = json.loads(completed.stdout)["runs"][0]["results"]

    assert [result["message"]["text"] for result in results] == [test_case.expected_message]


@pytest.mark.parametrize(
    "test_case",
    [
        IdempotencyTestCase(
            description="a formatted query is a fixed point of the formatter",
            source="select a, b from t where a > 1 and b in (select b from u) order by a",
            expected_exits=(0, 0),
        ),
    ],
    ids=lambda case: case.description,
)
def test_given_formatted_file_when_formatting_again_then_nothing_changes(
    tmp_path: Path, test_case: IdempotencyTestCase
) -> None:
    write_project(tmp_path, config=DUCKDB, files={"q.sql": test_case.source})

    first: subprocess.CompletedProcess[str] = run(tmp_path, "format", environment={})
    formatted: str = (tmp_path / "q.sql").read_text(encoding="utf-8")
    second: subprocess.CompletedProcess[str] = run(tmp_path, "format", "--check", environment={})

    assert (first.returncode, second.returncode) == test_case.expected_exits, second.stdout
    assert (tmp_path / "q.sql").read_text(encoding="utf-8") == formatted


@pytest.mark.parametrize(
    "test_case",
    [
        CacheTestCase(
            description="unchanged files reuse custom Rule results and edited files rerun them",
            files={
                "sql_rules/naming.py": SAMPLE_RULES,
                "models/q.sql": "SELECT * FROM tmp_orders\n",
            },
            edited={"models/q.sql": "SELECT * FROM tmp_customers\n"},
            expected_exits=(1, 1, 2),
            expected_cached_code="XSQLCLEANNAME001",
            expected_error="missing-python",
        ),
    ],
    ids=lambda case: case.description,
)
def test_given_unchanged_files_when_checking_again_then_custom_rules_come_from_the_cache(
    tmp_path: Path, test_case: CacheTestCase
) -> None:
    write_project(tmp_path, config=CUSTOM, files=test_case.files)
    no_python: dict[str, str] = {"SQLCLEAN_PYTHON": str(tmp_path / "missing-python")}

    first: subprocess.CompletedProcess[str] = run(tmp_path, "check", environment={})
    cached: subprocess.CompletedProcess[str] = run(tmp_path, "check", environment=no_python)
    write_project(tmp_path, config=CUSTOM, files=test_case.edited)
    changed: subprocess.CompletedProcess[str] = run(tmp_path, "check", environment=no_python)

    assert (first.returncode, cached.returncode, changed.returncode) == test_case.expected_exits
    assert test_case.expected_cached_code in cached.stdout
    assert test_case.expected_error in changed.stderr


@pytest.mark.parametrize(
    "test_case",
    [
        ManyFilesTestCase(
            description="1,200 files split across hosts report every finding in file order",
            file_count=1200,
            flagged_every=3,
            expected_finding_count=400,
        ),
    ],
    ids=lambda case: case.description,
)
def test_given_many_files_when_checking_custom_rules_then_every_host_share_reports(
    tmp_path: Path, test_case: ManyFilesTestCase
) -> None:
    flagged: range = range(0, test_case.file_count, test_case.flagged_every)
    files: dict[str, str] = {
        **{f"models/m{index:04}.sql": "SELECT a FROM x\n" for index in range(test_case.file_count)},
        **{f"models/m{index:04}.sql": "SELECT a FROM tmp_x\n" for index in flagged},
    }
    write_project(tmp_path, config=CUSTOM, files={"sql_rules/naming.py": SAMPLE_RULES, **files})

    completed: subprocess.CompletedProcess[str] = run(
        tmp_path, "check", "--output-format", "json", "--select", "XSQLCLEANNAME001", environment={}
    )
    report: dict[str, list[dict[str, object]]] = json.loads(completed.stdout)

    assert completed.returncode == 1, completed.stderr
    assert len(report["findings"]) == test_case.expected_finding_count
    assert [finding["path"] for finding in report["findings"]] == [
        f"models/m{index:04}.sql" for index in flagged
    ]


GENERATED: str = "<!-- generated-by: sqlclean skills -->"
STALE_PAGE: str = ".claude/skills/sqlclean/references/docs/removed.md"


@pytest.mark.parametrize(
    "test_case",
    [
        SkillsTestCase(
            description="default targets get the skill and its bundled docs",
            existing={},
            arguments=(),
            expected_exit=0,
            expected_entries={
                ".agents/skills/sqlclean/SKILL.md": True,
                ".agents/skills/sqlclean/references/docs/CONTENTS.md": True,
                ".claude/skills/sqlclean/references/docs/configuration.md": True,
                ".opencode/skills/sqlclean/SKILL.md": False,
            },
        ),
        SkillsTestCase(
            description="a generated page the package no longer ships is removed",
            existing={STALE_PAGE: GENERATED + "\n"},
            arguments=("--target", "claude"),
            expected_exit=0,
            expected_entries={STALE_PAGE: False, ".claude/skills/sqlclean/SKILL.md": True},
        ),
        SkillsTestCase(
            description="a hand-written skill file is not overwritten",
            existing={".claude/skills/sqlclean/SKILL.md": "my notes\n"},
            arguments=(),
            expected_exit=2,
            expected_entries={
                ".claude/skills/sqlclean/SKILL.md": False,
                ".agents/skills/sqlclean/SKILL.md": False,
            },
        ),
        SkillsTestCase(
            description="--force replaces a hand-written skill file",
            existing={".claude/skills/sqlclean/SKILL.md": "my notes\n"},
            arguments=("--force", "--target", "claude"),
            expected_exit=0,
            expected_entries={".claude/skills/sqlclean/SKILL.md": True},
        ),
    ],
    ids=lambda case: case.description,
)
def test_given_project_when_installing_skills_then_only_generated_files_are_written(
    tmp_path: Path, test_case: SkillsTestCase
) -> None:
    write_project(tmp_path, config=DUCKDB, files=test_case.existing)

    completed: subprocess.CompletedProcess[str] = run(
        tmp_path, "skills", *test_case.arguments, environment={}
    )

    assert completed.returncode == test_case.expected_exit, completed.stderr
    generated: dict[str, bool] = {
        path.relative_to(tmp_path).as_posix(): GENERATED in path.read_text(encoding="utf-8")
        for path in tmp_path.rglob("*.md")
    }
    assert {
        path: generated.get(path, False) for path in test_case.expected_entries
    } == test_case.expected_entries
