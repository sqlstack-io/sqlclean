//! `shared_statements`: the statements of SQL as the shared parser reads a dialect.

use sqlbabel_parse::parse_statements_with;
use sqlbabel_syntax::{CallMode, Dialect, ParseOptions};

use crate::dialects::models::Statements;

/// The statements of `sql` in `dialect` under `options`' guards, or why the shared parser refused it.
pub(crate) fn shared_statements(
    sql: &str,
    dialect: Dialect,
    (options, mode): (&ParseOptions, CallMode),
) -> Result<Statements, String> {
    parse_statements_with(sql, dialect, options, mode)
        .map(Statements::from)
        .map_err(|error| error.to_string())
}
