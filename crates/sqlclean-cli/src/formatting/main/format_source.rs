//! Format one SQL file: each statement in canonical layout, separated by one blank line.

use sqlclean::sql_facts::main::statement_ends::statement_ends;
use sqlclean::sql_lint::constants::LINT_API_VERSION;
use sqlclean::sql_lint::main::format_requests::format_requests;
use sqlclean::sql_lint::main::parse_sql::parse_sql;
use sqlclean::sql_lint::models::{FormatRequest, FormatResponse};
use sqlclean::sql_lint::types::HeldStatement;

use crate::formatting::constants::{FORMAT_REFUSAL as REFUSAL, STATEMENT_SEPARATOR};
use crate::formatting::models::Formatted;

/// `text` in canonical layout ending in one newline, each statement SQLBabel holds from layout kept as written, or unavailable, or why the formatter refused it.
pub fn format_source(
    text: &str,
    dialect: &str,
    (line_width, indent, max_function_call_depth): (usize, usize, usize),
) -> Result<Formatted, String> {
    let characters: Vec<char> = text.chars().collect();
    let Some(mut boundaries) = statement_ends(text, dialect, Some(max_function_call_depth))? else {
        return Ok(Formatted::Unavailable(format!(
            "SQL formatting is unavailable for the {dialect} dialect: SQLBabel does not parse it yet"
        )));
    };
    if let Some(last) = boundaries.last_mut() {
        *last = characters.len();
    }
    let mut chunks: Vec<String> = Vec::new();
    let mut held: Vec<HeldStatement> = Vec::new();
    let mut start: usize = 0;
    for end in boundaries {
        let chunk: String = characters[start..end].iter().collect();
        let formatted: String = match format_chunk(
            &chunk,
            start,
            dialect,
            (line_width, indent, max_function_call_depth),
        )? {
            Formatted::Sql(sql, kept) => {
                held.extend(kept);
                sql
            }
            unavailable @ Formatted::Unavailable(_) => return Ok(unavailable),
        };
        start = end;
        if !formatted.trim().is_empty() {
            chunks.push(formatted.trim_end().to_owned());
        }
    }
    if chunks.is_empty() {
        let comments: &str = text.trim();
        return Ok(Formatted::Sql(
            if comments.is_empty() {
                String::new()
            } else {
                format!("{comments}\n")
            },
            held,
        ));
    }
    Ok(Formatted::Sql(
        chunks.join(STATEMENT_SEPARATOR) + "\n",
        held,
    ))
}

/// One statement at character `offset`: in canonical layout, kept as written when SQLBabel holds its form, unavailable, or else the formatter's refusal, which names any parse error.
fn format_chunk(
    chunk: &str,
    offset: usize,
    dialect: &str,
    options: (usize, usize, usize),
) -> Result<Formatted, String> {
    let statement: &str = chunk.trim();
    let reason: String = match format_statement(statement, dialect, options) {
        Err(reason) => reason,
        formatted => return formatted,
    };
    let held: Vec<HeldStatement> = match parse_sql(statement, dialect, Some(options.2)) {
        Ok(parsed) => parsed.held,
        Err(_) => Vec::new(),
    };
    if held.is_empty() {
        return Err(reason);
    }
    let leading: usize = chunk
        .chars()
        .take_while(|character| character.is_whitespace())
        .count();
    let shift: usize = offset + leading;
    Ok(Formatted::Sql(
        statement.to_owned(),
        held.into_iter()
            .map(|kept| HeldStatement {
                start: kept.start + shift,
                end: kept.end + shift,
                ..kept
            })
            .collect(),
    ))
}

fn format_statement(
    sql: &str,
    dialect: &str,
    (line_width, indent, max_function_call_depth): (usize, usize, usize),
) -> Result<Formatted, String> {
    let request = FormatRequest {
        version: LINT_API_VERSION,
        sql: sql.to_owned(),
        dialect: dialect.to_owned(),
        line_width: Some(line_width),
        indent: Some(indent),
        max_function_call_depth: Some(max_function_call_depth),
        ..FormatRequest::default()
    };
    let response: FormatResponse = format_requests(vec![request])
        .pop()
        .ok_or_else(|| REFUSAL.to_owned())?;
    if let Some(reason) = response.unavailable {
        Ok(Formatted::Unavailable(reason))
    } else if response.formatted {
        Ok(Formatted::Sql(response.sql, Vec::new()))
    } else {
        Err(response.reason.unwrap_or_else(|| REFUSAL.to_owned()))
    }
}
