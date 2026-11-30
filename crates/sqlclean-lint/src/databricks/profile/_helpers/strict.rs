//! Databricks's own strict parser, with where it stopped when it refuses SQL, and the statements it holds from layout.

use sqlbabel_parse::databricks::{StrictFailure, parse_strict, parse_strict_reviewed};
use sqlbabel_syntax::{Expression, Gap, Parsed};

use crate::databricks::profile::constants::HELD_FORMS;
use crate::dialects::models::Statements;
use crate::lint::models::HeldStatement;

/// The statements Databricks's own parser reads from `sql`, each one SQLBabel holds from layout read as its tree; on refusal, its byte position and parse message, if any.
pub(crate) fn strict_parse(sql: &str) -> Result<Statements, (usize, Option<String>)> {
    let reviewed: Parsed = parse_strict_reviewed(sql).map_err(refusal)?;
    if !reviewed.statements.iter().any(is_command) {
        return Ok(reviewed.statements.into());
    }
    let trees: Vec<Expression> = parse_strict(sql).map_err(refusal)?.statements;
    if trees.len() != reviewed.statements.len() {
        return Ok(reviewed.statements.into());
    }
    let mut held_gaps = reviewed
        .gaps
        .iter()
        .filter(|gap| HELD_FORMS.contains(&gap.construct));
    let mut cursor: usize = 0;
    let mut read: Statements = Statements::default();
    for (statement, tree) in reviewed.statements.into_iter().zip(trees) {
        let Expression::Command(command) = &statement else {
            read.statements.push(statement);
            continue;
        };
        let gaps: Vec<&'static str> = standalone_gaps(&command.this);
        let held: usize = gaps.iter().filter(|form| HELD_FORMS.contains(form)).count();
        let own: Vec<&Gap> = held_gaps.by_ref().take(held).collect();
        match own.first().filter(|_| held > 0 && held == gaps.len()) {
            Some(gap) => match located(sql, &command.this, (gap.start, cursor)) {
                Some(start) => {
                    cursor = start + command.this.len();
                    read.held.push(HeldStatement {
                        form: gaps[0],
                        start: sql[..start].chars().count(),
                        end: sql[..cursor].chars().count(),
                    });
                    read.statements.push(tree);
                }
                None => read.statements.push(statement),
            },
            None => read.statements.push(statement),
        }
    }
    Ok(read)
}

fn refusal(failure: StrictFailure) -> (usize, Option<String>) {
    match failure {
        StrictFailure::Parse(error) => (error.position, Some(error.message)),
        StrictFailure::Uncovered { position } => (position, None),
    }
}

fn is_command(statement: &Expression) -> bool {
    matches!(statement, Expression::Command(_))
}

/// The forms the reviewed reading keeps as gaps in one statement's text read alone; none when it does not read alone, so it is not held and lint refuses it as opaque.
fn standalone_gaps(text: &str) -> Vec<&'static str> {
    match parse_strict_reviewed(text) {
        Ok(parsed) => parsed.gaps.into_iter().map(|gap| gap.construct).collect(),
        Err(_) => Vec::new(),
    }
}

/// The byte offset, at or after `cursor`, where `text` stands in `sql` around the held gap starting at `gap_start`.
fn located(sql: &str, text: &str, (gap_start, cursor): (usize, usize)) -> Option<usize> {
    (cursor..=gap_start.min(sql.len()))
        .filter(|start| sql.is_char_boundary(*start))
        .find(|start| sql[*start..].starts_with(text) && gap_start < start + text.len())
}
