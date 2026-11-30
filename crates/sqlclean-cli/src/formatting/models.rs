//! What formatting one file yields.

use sqlclean::sql_lint::types::HeldStatement;

/// A file in canonical layout with the statements left as written because SQLBabel holds their form from layout, or why its dialect cannot be formatted yet; a notice, not a refusal.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Formatted {
    Sql(String, Vec<HeldStatement>),
    Unavailable(String),
}
