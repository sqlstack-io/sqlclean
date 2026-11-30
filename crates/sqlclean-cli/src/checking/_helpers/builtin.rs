//! The built-in Rules on one file, through the engine.

use std::collections::BTreeSet;

use sqlclean::sql_lint::constants::LINT_API_VERSION;
use sqlclean::sql_lint::main::fill_finding_path::fill_finding_path;
use sqlclean::sql_lint::main::lint::lint;
use sqlclean::sql_lint::types::{LintDiagnostic, LintRequest};

use crate::checking::constants::{
    HELD_CODE, PARSE_ERROR_CODE, PARSE_ERROR_MESSAGE, PARSE_ERROR_REMEDIATION, UNAVAILABLE_CODE,
    UNSAFE_FIX_BUILTIN_RULES,
};
use crate::checking::models::{Finding, FixSafety};
use crate::config::constants::CONFIG_FILE_NAME;
use crate::config::models::Thresholds;
use crate::discovery::models::SourceFile;
use crate::positions::models::Edit;

/// The built-in findings of `file` with a marker for each held statement, or its one parse-error finding or unavailable-dialect marker.
pub(crate) fn builtin_findings(
    file: &SourceFile,
    codes: &BTreeSet<String>,
    (thresholds, max_function_call_depth): (Thresholds, usize),
) -> Vec<Finding> {
    let request = LintRequest {
        version: LINT_API_VERSION,
        sql: file.text.clone(),
        dialect: file.dialect.clone(),
        enabled_rules: Some(codes.iter().cloned().collect()),
        max_literal_length: Some(thresholds.max_literal_length),
        max_ranking_order_by: Some(thresholds.max_ranking_order_by),
        max_function_call_depth: Some(max_function_call_depth),
        config_file: Some(CONFIG_FILE_NAME.to_owned()),
        ..LintRequest::default()
    };
    match lint(request) {
        Ok(response) if response.unavailable.is_some() => vec![Finding {
            code: UNAVAILABLE_CODE.to_owned(),
            path: file.path.clone(),
            start: 0,
            end: 0,
            message: response.unavailable.unwrap_or_default(),
            remediation: String::new(),
            edits: Vec::new(),
            fix: None,
        }],
        Ok(response) => response
            .diagnostics
            .into_iter()
            .map(|diagnostic| finding(file, diagnostic))
            .chain(response.held.into_iter().map(|held| Finding {
                code: HELD_CODE.to_owned(),
                path: file.path.clone(),
                start: held.start,
                end: held.end,
                message: held.form.to_owned(),
                remediation: String::new(),
                edits: Vec::new(),
                fix: None,
            }))
            .collect(),
        Err(error) => vec![parse_error(file, &error)],
    }
}

/// The finding for a file the parser rejects.
pub(crate) fn parse_error(file: &SourceFile, error: &str) -> Finding {
    Finding {
        code: PARSE_ERROR_CODE.to_owned(),
        path: file.path.clone(),
        start: 0,
        end: 0,
        message: format!("{PARSE_ERROR_MESSAGE} as {}: {error}", file.dialect),
        remediation: PARSE_ERROR_REMEDIATION.to_owned(),
        edits: Vec::new(),
        fix: None,
    }
}

fn finding(file: &SourceFile, diagnostic: LintDiagnostic) -> Finding {
    let edits: Vec<Edit> = diagnostic
        .fix
        .into_iter()
        .map(|edit| Edit {
            start: edit.start,
            end: edit.end,
            text: edit.replacement,
        })
        .collect();
    Finding {
        code: diagnostic.code.to_owned(),
        path: file.path.clone(),
        start: diagnostic.start,
        end: diagnostic.end,
        message: diagnostic.message.into_owned(),
        remediation: fill_finding_path(&diagnostic.remediation, &file.path),
        fix: (!edits.is_empty()).then(|| builtin_fix_safety(diagnostic.code)),
        edits,
    }
}

/// How safe the fixes of the built-in Rule `code` are.
pub(crate) fn builtin_fix_safety(code: &str) -> FixSafety {
    if UNSAFE_FIX_BUILTIN_RULES.contains(&code) {
        FixSafety::Unsafe
    } else {
        FixSafety::Safe
    }
}
