//! Text semantics of Python's `re` and `str` that the `regex` crate and `std` do not share.
//!
//! Python is the reference implementation of the router. Two differences change routing
//! decisions and are emulated here:
//!
//! - `\w` in Python `re` (str patterns) is exactly `str.isalnum()` or `_`, i.e. Unicode
//!   categories L* and N* plus underscore. The `regex` crate's Unicode `\w` also includes
//!   combining marks and joiners, so `\b` fails inside NFD text such as `api\u{301}`.
//! - `str.split()` also splits on U+001C..U+001F, which `char::is_whitespace` excludes.

use regex::{Regex, RegexBuilder};

/// Python `re` word character class (verified against CPython 3.12 for every code point).
const PY_WORD_CHARS: &str = r"\p{L}\p{N}_";

/// Case-insensitive regex for `\b(?:alternatives)\b` with Python word boundaries.
///
/// The keyword is captured in group 1 so counting can resume right after it, as
/// `re.findall` does, without consuming the trailing separator.
pub(crate) fn word_regex(prefix: &str, alternatives: &str) -> Regex {
    let pattern = format!(
        r"{prefix}(?:^|[^{w}])({alternatives})(?:[^{w}]|$)",
        w = PY_WORD_CHARS
    );
    RegexBuilder::new(&pattern)
        .case_insensitive(true)
        .build()
        .expect("router patterns must compile")
}

/// Number of non-overlapping keyword matches, equivalent to `len(re.findall(...))`.
pub(crate) fn count_words(regex: &Regex, text: &str) -> usize {
    let mut count = 0;
    let mut at = 0;
    while let Some(keyword) = regex.captures_at(text, at).and_then(|found| found.get(1)) {
        count += 1;
        at = keyword.end();
    }
    count
}

fn is_python_space(character: char) -> bool {
    character.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&character)
}

/// Equivalent to `len(text.split())`.
pub(crate) fn split_count(text: &str) -> usize {
    text.split(is_python_space)
        .filter(|part| !part.is_empty())
        .count()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn combining_mark_after_keyword_is_a_boundary_like_python() {
        let api = word_regex("", "api|git");
        assert!(api.is_match("la api\u{301} falla"));
        assert!(api.is_match("api\u{200d}"));
        assert!(!api.is_match("el_api"));
        assert!(!api.is_match("rapido"));
    }

    #[test]
    fn counting_does_not_consume_shared_separators() {
        let connectors = word_regex("", "and|y|luego");
        assert_eq!(count_words(&connectors, "y y y"), 3);
        assert_eq!(count_words(&connectors, "yy y"), 1);
        assert_eq!(count_words(&connectors, "y\u{301} luego"), 2);
    }

    #[test]
    fn split_matches_python_str_split() {
        assert_eq!(split_count("a\u{1c}b c\u{a0}d  "), 4);
        assert_eq!(split_count(""), 0);
    }
}
