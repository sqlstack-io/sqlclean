//! What the readings of a tree return.

use sqlbabel_syntax::Expression;
use sqlbabel_syntax::expressions::names::models::Star;

/// One projection of a select list.
#[derive(Debug)]
pub(crate) enum Projection<'a> {
    Named {
        name: String,
        expression: &'a Expression,
    },
    Star(&'a Star),
    Unnamed,
}
