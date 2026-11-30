//! What a dialect's lint profile says.

use sqlbabel_syntax::Expression;

use crate::dialects::types::{ReadStatements, ReadTokens};
use crate::lint::models::HeldStatement;

/// The statements a dialect reads from some SQL, and which of them SQLBabel holds from layout.
#[derive(Debug, Default)]
pub(crate) struct Statements {
    pub(crate) statements: Vec<Expression>,
    pub(crate) held: Vec<HeldStatement>,
}

impl From<Vec<Expression>> for Statements {
    fn from(statements: Vec<Expression>) -> Self {
        Self {
            statements,
            held: Vec::new(),
        }
    }
}

/// How one dialect's SQL is read, and the lint facts only it has.
#[derive(Clone, Copy, Debug)]
pub(crate) struct LintProfile {
    pub(crate) tokens: ReadTokens,
    pub(crate) statements: ReadStatements,
    /// The parser writes `IS DISTINCT FROM` as NOT over `IS NOT DISTINCT FROM`.
    pub(crate) negated_distinct_from: bool,
    /// Other dialects' aggregates the dialect has none of, so a call of one has an unknown kind.
    pub(crate) foreign_aggregates: &'static [&'static str],
    /// The parser keeps aggregate calls as plain calls, so they are told apart by name.
    pub(crate) plain_call_aggregates: bool,
    /// The dialect's own aggregates, for a parser that keeps them as plain calls.
    pub(crate) named_aggregates: &'static [&'static str],
    /// Of those, the aggregates that are scalar with more than one argument.
    pub(crate) single_argument_aggregates: &'static [&'static str],
    /// JSON parse functions that take one string argument, in upper case.
    pub(crate) json_parse_functions: &'static [&'static str],
    /// The resolved name of a name as written, quoted or not, by SQLBabel's profile.
    pub(crate) resolved_name: fn(&str, bool) -> String,
    /// Whether two resolved names name the same object, by SQLBabel's profile.
    pub(crate) same_name: fn(&str, &str) -> bool,
    /// The character that quotes a name.
    pub(crate) identifier_quote: char,
    /// `UNION DISTINCT` is valid, so a bare UNION may be spelled out.
    pub(crate) union_distinct: bool,
}
