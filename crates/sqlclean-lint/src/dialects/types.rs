//! Types of the dialect profiles.

use sqlbabel_syntax::tokens::models::Token;
use sqlbabel_syntax::{CallMode, ParseOptions};

use crate::dialects::models::Statements;

/// The tokens of some SQL as a dialect reads them, or why it cannot.
pub(crate) type ReadTokens = fn(&str) -> Result<Vec<Token>, String>;
/// The statements of some SQL as a dialect parses them, under the shared parser's guards, or why it cannot.
pub(crate) type ReadStatements = fn(&str, &ParseOptions, CallMode) -> Result<Statements, String>;
#[cfg(feature = "native-parsers")]
/// A dialect's own strict parse of some SQL; on refusal, its byte position and parse message, if any.
pub(crate) type StrictParse = fn(&str) -> Result<Statements, (usize, Option<String>)>;
