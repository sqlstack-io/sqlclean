//! Databricks forms SQLBabel reads as trees but holds from layout are linted from their tree, and their findings carry no fix.

use serde_json::{Value, json};

use crate::lint::constants::HELD_FORM_FIX_REASON;
use crate::lint::main::engine::lint_json;
use crate::lint::tests::helpers;
use crate::lint::tests::test_types;

#[test]
fn given_databricks_statements_when_linting_then_only_those_in_a_held_form_are_listed_and_lose_their_fixes()
 {
    let test_cases = [
        test_types::HeldFormTestCase {
            description: "a statement in a reviewed form, which is not held and keeps its fix",
            sql: "SELECT a FROM t WHERE b = NULL",
            expected_held: &[],
            expected_findings: &[("SQLCLEAN001", 24, true)],
        },
        test_types::HeldFormTestCase {
            description: "a column altered, with nothing to find",
            sql: "ALTER TABLE t ALTER COLUMN i SET DEFAULT 10",
            expected_held: &[("alter_column", 0, 43)],
            expected_findings: &[],
        },
        test_types::HeldFormTestCase {
            description: "a connection altered",
            sql: "ALTER CONNECTION c1 OWNER TO u1",
            expected_held: &[("alter_connection", 0, 31)],
            expected_findings: &[],
        },
        test_types::HeldFormTestCase {
            description: "query tags set",
            sql: "SET QUERY_TAGS['k'] = 'v'",
            expected_held: &[("query_tags", 0, 25)],
            expected_findings: &[],
        },
        test_types::HeldFormTestCase {
            description: "a NULL comparison in a query written to a directory",
            sql: "INSERT OVERWRITE DIRECTORY 'x' SELECT a FROM t WHERE b = NULL",
            expected_held: &[("insert_overwrite_directory_hive", 0, 61)],
            expected_findings: &[("SQLCLEAN001", 55, false)],
        },
        test_types::HeldFormTestCase {
            description: "a NULL comparison in a SQL function's body",
            sql: "CREATE FUNCTION f(x INT) RETURNS INT RETURN (SELECT a FROM t WHERE b = NULL)",
            expected_held: &[("create_sql_function", 0, 76)],
            expected_findings: &[("SQLCLEAN001", 69, false)],
        },
        test_types::HeldFormTestCase {
            description: "a held statement with a CTE between fixable statements, after a two-byte character",
            sql: "SELECT 'é' AS a FROM t WHERE b = NULL;\nINSERT OVERWRITE DIRECTORY 'x' WITH c AS (SELECT a, b FROM t) SELECT a FROM c WHERE b = NULL;\nSELECT a FROM t WHERE b = NULL",
            expected_held: &[("insert_overwrite_directory_hive", 39, 131)],
            expected_findings: &[
                ("SQLCLEAN001", 31, true),
                ("SQLCLEAN001", 125, false),
                ("SQLCLEAN001", 157, true),
            ],
        },
    ];
    for test_case in test_cases {
        let request: Value = json!({"version": 1, "sql": test_case.sql, "dialect": "databricks"});
        let response: Value =
            serde_json::from_str(&lint_json(&request.to_string()).expect(test_case.description))
                .expect(test_case.description);
        let held: Vec<(&str, u64, u64)> = response
            .get("held")
            .and_then(Value::as_array)
            .map(|statements| statements.iter().map(helpers::held_statement).collect())
            .unwrap_or_default();
        assert_eq!(
            held.as_slice(),
            test_case.expected_held,
            "{}",
            test_case.description
        );
        let findings: &[Value] = response["diagnostics"]
            .as_array()
            .expect(test_case.description);
        assert_eq!(
            findings
                .iter()
                .map(helpers::fix_presence)
                .collect::<Vec<_>>()
                .as_slice(),
            test_case.expected_findings,
            "{}",
            test_case.description
        );
        assert_eq!(
            findings
                .iter()
                .map(|found| found["fix_unavailable_reason"].as_str())
                .collect::<Vec<_>>(),
            test_case
                .expected_findings
                .iter()
                .map(|(_, _, fixed)| (!fixed).then_some(HELD_FORM_FIX_REASON))
                .collect::<Vec<_>>(),
            "{}",
            test_case.description
        );
    }
}
