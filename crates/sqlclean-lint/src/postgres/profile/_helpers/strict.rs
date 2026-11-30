//! PostgreSQL's own strict parser, with where it stopped when it refuses SQL.

use sqlbabel_parse::postgres::{StrictFailure, parse_strict};

use crate::dialects::models::Statements;

/// The statements PostgreSQL's own parser reads from `sql`; on refusal, its byte position and parse message, if any.
pub(crate) fn strict_parse(sql: &str) -> Result<Statements, (usize, Option<String>)> {
    match parse_strict(sql) {
        Ok(parsed) => Ok(parsed.statements.into()),
        Err(StrictFailure::Parse(error)) => Err((error.position, Some(error.message))),
        Err(StrictFailure::Uncovered { position }) => Err((position, None)),
    }
}
