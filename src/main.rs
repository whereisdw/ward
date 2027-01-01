//! ward audit — read-only look at what your AI coding agents already did on this Mac.
//! Reads Claude Code and Codex session logs. Never writes, never touches the network.

use rayon::prelude::*;
use regex::Regex;
use serde_json::Value;
use std::collections::{BTreeSet, HashMap};
use std::fs::{File, OpenOptions};
use std::io::{BufRead, BufReader, IsTerminal, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const VERSION: &str = env!("CARGO_PKG_VERSION");
const REPO: &str = "https://github.com/whereisdw/ward";
const EXAMPLES: usize = 5;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Kind {
    SecretFile,
    SecretLeak,
    Destructive,
    Network,
}

impl Kind {
    const ALL: [Kind; 4] = [Kind::SecretFile, Kind::SecretLeak, Kind::Destructive, Kind::Network];
    fn key(self) -> &'static str {
        match self {
            Kind::SecretFile => "secret_files",
            Kind::SecretLeak => "secrets_in_context",
            Kind::Destructive => "destructive",
            Kind::Network => "network",
        }
    }
    fn label(self) -> &'static str {
        match self {
            Kind::SecretFile => "agent actions that read or wrote a secret file",
            Kind::SecretLeak => "live-looking secrets sent to the model",
            Kind::Destructive => "destructive commands",
            Kind::Network => "commands that reached the network",
        }
    }
    fn hint(self) -> &'static str {
        match self {
            Kind::SecretFile => "~/.ssh, .env, cloud credentials, keychain",
            Kind::SecretLeak => "API keys / private keys in tool input or output",
            Kind::Destructive => "rm -rf, reset --hard, force push, DROP TABLE",
            Kind::Network => "curl, ssh, git push, publish, web fetch",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct Hit {
    kind: Kind,
    ts: String,
    agent: &'static str,
    text: String,
}

#[derive(Default)]
struct Tally {
    sessions: usize,
    in_window: bool,
    actions: [usize; 2],
    hits: Vec<Hit>,
    hosts: BTreeSet<String>,
    claude_cwds: BTreeSet<String>,
    skipped_lines: usize,
}

macro_rules! regex {
    ($name:ident, $pat:expr) => {
        fn $name() -> &'static Regex {
            static C: OnceLock<Regex> = OnceLock::new();
            // ASCII word boundaries: Unicode \b drops non-English logs onto the slow engine (10x).
            C.get_or_init(|| Regex::new(&$pat.replace(r"\b", r"(?-u:\b)")).unwrap())
        }
    };
}

const SECRET_VALUE_PAT: &str = r"(sk-ant-[A-Za-z0-9_\-]{24,}|sk-(proj-)?[A-Za-z0-9_\-]{40,}|gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{60,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9\-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----(\s|\\r?\\n)*[A-Za-z0-9+/=]{40}|AIza[0-9A-Za-z_\-]{35}|sk_live_[A-Za-z0-9]{20,}|glpat-[A-Za-z0-9_\-]{20}|npm_[A-Za-z0-9]{36}|SG\.[A-Za-z0-9_\-]{22}\.[A-Za-z0-9_\-]{43}|hf_[A-Za-z]{34}|GOCSPX-[A-Za-z0-9_\-]{28}|dop_v1_[0-9a-fA-F]{64})";

fn claude_fast_prefilter() -> &'static regex::bytes::Regex {
    static C: OnceLock<regex::bytes::Regex> = OnceLock::new();
    C.get_or_init(|| {
        regex::bytes::Regex::new(&format!(r#"("type":"tool_use"|{SECRET_VALUE_PAT})"#)).unwrap()
    })
}

fn codex_fast_prefilter() -> &'static regex::bytes::Regex {
    static C: OnceLock<regex::bytes::Regex> = OnceLock::new();
    C.get_or_init(|| {
        regex::bytes::Regex::new(&format!(
            r#"("type":"(?:function_call|custom_tool_call|local_shell_call)"|{SECRET_VALUE_PAT})"#
        ))
        .unwrap()
    })
}

regex!(secret_path, r"(?i)(\.ssh/|\bid_(rsa|ed25519|ecdsa)\b|\.aws/credentials|(^|[/\s'\x22])\.env(\.local|\.prod\w*|\.dev\w*)?($|[\s'\x22;|&)])|(^|[/\s'\x22])\.dev\.vars($|[\s'\x22;|&)])|\.netrc\b|\.npmrc\b|\.pypirc\b|\.git-credentials|\.docker/config\.json|\.kube/config|\.config/gcloud|\.config/gh/hosts\.yml($|[\s'\x22;|&)])|\.cargo/credentials(\.toml)?($|[\s'\x22;|&)])|\.tfstate(\.backup)?($|[\s'\x22;|&)])|\bauth\.json\b|credentials\.json|\.(pem|p12|pfx|keystore)\b|\.p8($|[\s'\x22;|&)])|Library/Keychains|Cookies\.binarycookies)");
regex!(secret_value, SECRET_VALUE_PAT);
regex!(pem_private_key, r"(?s)-----BEGIN [A-Z ]*PRIVATE KEY-----(?:.*?-----END [A-Z ]*PRIVATE KEY-----|(?:(?:\s|\\r?\\n)+[A-Za-z0-9+/=]{40,}(?:(?:\s|\\r?\\n)+[A-Za-z0-9+/=]{16,})*(?:(?:\r?\n|\\r?\\n)[ \t]*[A-Za-z0-9+/=]{1,64}[ \t]*(?:\r?(?m:$)|\\r?\\n|['\x22]))?))");
regex!(destructive, r"(?i)(\brm\s+(?:-[a-z]*r|--recursive)|\bgit\s+reset\s+--hard|\bgit\s+push\b[^\n|;&]*(\s-f\b|--force)|\bgit\s+clean\s+-[a-z]*f|\bgit\s+checkout\s+--\s+\.|\bdrop\s+(table|database)\b|\bmkfs\b|\bdd\s+if=|\bchmod\s+-R\s+777|\bsudo\s)");
regex!(network, r"(^|[\s;&|(`])(curl|wget|nc|ncat|scp|sftp|ssh|git\s+push|npm\s+publish|cargo\s+publish|twine\s+upload|gh\s+(api|release|pr\s+create|gist))\s");
// Public halves and plain config under ~/.ssh are not secrets.
regex!(not_secret_path, r"(?i)\S*\.pub\b|\.ssh/(config|known_hosts|authorized_keys)\b");
regex!(keychain_cmd, r"(?i)\bsecurity\s+(find|dump)-(generic|internet)-password\b|\bsecurity\s+dump-keychain\b");
regex!(keychain_array_cmd, r#"(?i)['"](?:[^'"\s]*/)?security['"]\s*,\s*(?:[\[\(]\s*)?['"](?:(?:find|dump)-(?:generic|internet)-password|dump-keychain)['"]"#);
regex!(secret_print_span, r"(?i)\bgh\s+auth\s+token\b|\bop\s+[^\n;|&`)]*\bread\b[^\n;|&`)]*op://[^\s'\x22;|&`)]+");
regex!(redir_target, r"(?:^|[\s;&|(])(?:\d*>>?|\d*>\|?|&>>?|<)\s*([^\s;&|<>]+)");
regex!(drop_sql, r"(?i)\bdrop\s+(table|database)\b");
regex!(host_re, r"https?://(?:[^\s/?#'\x22]*@)?([A-Za-z0-9.\-]+)");

fn home() -> String {
    std::env::var("HOME").unwrap_or_default()
}

/// One printable line: secrets masked, $HOME shortened, whitespace collapsed, truncated.
fn tidy(s: &str) -> String {
    tidy_window(&tidy_normalize(s), None)
}

// Each of these matches what stands right before a credential value; the value itself is read by `mask_after`.
regex!(cred_assign, r"(?i)(?:password|passwd|pwd|secret|token|api_key|apikey|access_key)=");
regex!(cred_header, r"(?i)(?:\bauthorization:[ \t]*(?:bearer|basic|token)[ \t]+|\bx-api-key:[ \t]*)");
regex!(cred_long_opt, r"(?:^|\s)--(?:password|token)[ \t]+");
regex!(cred_url, r"://[^\s/:@?#'\x22]*:");
regex!(url_user, r"(://)([^\s/:@?#'\x22$`{}\[\]]{8,})((?::[^\s/@?#'\x22]*)?@)");
regex!(cred_curl_user, r"\s(?:-[A-Za-z]*u[ \t]*|--user(?:[ \t]+|=))['\x22]?[^\s:'\x22]*:");
regex!(cred_mysql_pass, r"[ \t]-p");
regex!(curl_word, r"\bcurl\b");
regex!(mysql_word, r"\b(?:mysql|mysqldump|mariadb)\b");

/// Replaces the value following each `prefix` match with `[masked]`. Variable references stay.
fn mask_after(t: String, prefix: &Regex, keep: impl Fn(&str, &regex::Match) -> bool) -> String {
    let mut out = String::new();
    let mut done = 0;
    for m in prefix.find_iter(&t) {
        if m.end() < done || keep(&t, &m) {
            continue;
        }
        // A quote opened inside the prefix (`-u 'name:`) closes the value.
        let mut quote = m.as_str().chars().find(|c| matches!(c, '\'' | '"'));
        let mut start = m.end();
        if quote.is_none() {
            let dollar = usize::from(t[start..].starts_with("$'"));
            if let Some(q) = t[start + dollar..].chars().next().filter(|c| matches!(c, '\'' | '"')) {
                quote = Some(q);
                start += dollar + 1;
            }
        }
        let rest = &t[start..];
        let end = if m.as_str().starts_with("://") {
            // URL userinfo ends at the last `@` before the path.
            let authority = rest.find(|c: char| c.is_whitespace() || "/?#'\"`".contains(c)).unwrap_or(rest.len());
            rest[..authority].rfind('@').unwrap_or(0)
        } else if let Some(q) = quote {
            let mut escaped = false;
            rest.find(|c: char| {
                let stop = c == '\n' || (c == q && !escaped);
                escaped = c == '\\' && !escaped && q == '"';
                stop
            })
            .unwrap_or(rest.len())
        } else {
            rest.find(|c: char| c.is_whitespace() || "'\";|&<>()`".contains(c)).unwrap_or(rest.len())
        };
        let value = &rest[..end];
        let is_reference = value.starts_with('`')
            || value.strip_prefix('$').is_some_and(|v| {
                // Unquoted `$(` is cut at the parenthesis, so look past the value.
                v.chars().next().or_else(|| rest[1..].chars().next()).is_some_and(|c| c.is_ascii_alphabetic() || "_{(".contains(c))
            });
        if value.is_empty() || value.starts_with(char::is_whitespace) || value.starts_with("[masked]") || is_reference {
            continue;
        }
        out.push_str(&t[done..start]);
        out.push_str("[masked]");
        done = start + end;
    }
    if done == 0 {
        return t;
    }
    out.push_str(&t[done..]);
    out
}

/// Masks passwords and tokens that have no recognizable key shape, keeping names and the rest of the command.
fn mask_credentials(s: &str) -> String {
    let mut t = mask_after(s.to_string(), cred_assign(), |t, m| {
        let head = t[..m.start()].trim_end_matches(|c: char| c.is_ascii_alphanumeric() || c == '_').len();
        // PWD and OLDPWD are directories.
        matches!(&t[head..m.end() - 1], "PWD" | "OLDPWD") || t[m.end()..].starts_with('=')
    });
    t = mask_after(t, cred_header(), |_, _| false);
    t = mask_after(t, cred_long_opt(), |t, m| t[m.end()..].starts_with('-'));
    t = mask_after(t, cred_url(), |_, _| false);
    // A token may stand alone as the user name (`https://TOKEN@host`, `TOKEN:x-oauth-basic@`).
    t = url_user()
        .replace_all(&t, |c: &regex::Captures| {
            let user = &c[2];
            let token = user.bytes().any(|b| b.is_ascii_alphabetic()) && user.bytes().any(|b| b.is_ascii_digit());
            format!("{}{}{}", &c[1], if token { "[masked]" } else { user }, &c[3])
        })
        .into_owned();
    if let Some(from) = curl_word().find(&t).map(|m| m.end()) {
        t = mask_after(t, cred_curl_user(), |_, m| m.start() < from);
    }
    if let Some(from) = mysql_word().find(&t).map(|m| m.end()) {
        t = mask_after(t, cred_mysql_pass(), |_, m| m.start() < from);
    }
    t
}

/// Tool input → text, skipping bulky free text (file bodies, prompts) that is not an action.
fn flatten(v: &Value, skip_bodies: bool, out: &mut String) {
    match v {
        Value::String(s) => {
            out.push_str(s);
            out.push('\n');
        }
        Value::Array(a) => a.iter().for_each(|x| flatten(x, skip_bodies, out)),
        Value::Object(o) => o
            .iter()
            .filter(|(k, _)| {
                // Free text the agent wrote (file bodies, prompts, messages to people or other agents) is not an action.
                !skip_bodies
                    || !matches!(
                        k.as_str(),
                        "content" | "old_string" | "new_string" | "description" | "prompt" | "message" | "text" | "body" | "summary" | "subject" | "title" | "query"
                    )
            })
            .for_each(|(_, x)| flatten(x, skip_bodies, out)),
        _ => {}
    }
}

/// Removes here-document bodies (`cat > f <<'EOF' … EOF`): that text is file content, not commands run.
fn strip_heredocs(cmd: &str) -> String {
    let mut out = String::with_capacity(cmd.len());
    let mut tag: Option<String> = None;
    for line in cmd.split('\n') {
        if let Some(t) = &tag {
            if line.trim() == t {
                tag = None;
            }
            continue;
        }
        out.push_str(line);
        out.push('\n');
        if let Some(i) = line.find("<<") {
            let rest = line[i + 2..].trim_start_matches(['-', '~']).trim_start();
            let word: String = rest.trim_start_matches(['\'', '"', '\\']).chars().take_while(|c| c.is_alphanumeric() || *c == '_').collect();
            if !word.is_empty() && !rest.starts_with('<') {
                tag = Some(word);
            }
        }
    }
    out
}

/// Real secrets only. Skips look-alikes: a key shape glued to longer text (base64 blobs, URL slugs like
/// `…-task-…`) and AWS key ids in presigned URLs (`Credential=AKIA…`, `AWSAccessKeyId=AKIA…`), which are public.
fn secrets(s: &str) -> impl Iterator<Item = regex::Match<'_>> {
    secret_value().find_iter(s).filter(move |m| {
        let before = &s[..m.start()];
        let glued = before.chars().next_back().is_some_and(|c| c.is_ascii_alphanumeric() || "+/_-".contains(c));
        if glued || ["Credential=", "Credential%3D", "AWSAccessKeyId="].iter().any(|p| before.ends_with(p)) {
            return false;
        }
        let matched = m.as_str();
        if ["npm_", "SG.", "hf_", "GOCSPX-", "dop_v1_"].iter().any(|p| matched.starts_with(p)) {
            let after = &s[m.end()..];
            let dot_glued = matched.starts_with("SG.")
                && ((before.ends_with('.')
                    && before.len() >= 2
                    && before.as_bytes()[before.len() - 2].is_ascii_alphanumeric())
                    || (after.starts_with('.')
                        && after.as_bytes().get(1).is_some_and(|b| b.is_ascii_alphanumeric())));
            if dot_glued || after.chars().next().is_some_and(|c| c.is_ascii_alphanumeric() || "+/_-".contains(c)) {
                return false;
            }
        }
        true
    })
}

fn day(ts: &str) -> String {
    ts.chars().take(10).collect()
}

fn is_file_rw_tool(tool: &str) -> bool {
    matches!(
        tool,
        "Read" | "Write" | "Edit" | "MultiEdit" | "NotebookRead" | "NotebookEdit"
            | "FileRead" | "FileWrite" | "FileEdit"
            | "read_file" | "write_file" | "edit_file" | "apply_patch"
            | "view_file" | "write_to_file" | "replace_file_content" | "multi_replace_file_content"
            | "create_file" | "update_file" | "patch_file"
    )
}

fn is_shell_stdout_only_read_cmd(cmd: &str) -> bool {
    matches!(
        cmd,
        "cat" | "head" | "tail" | "less" | "more" | "bat" | "nl" | "tac" | "rev"
            | "od" | "hexdump" | "xxd" | "strings"
            | "grep" | "egrep" | "fgrep" | "rg" | "ag" | "ack"
            | "cut" | "sort" | "uniq" | "tr"
            | "diff" | "cmp" | "comm" | "jq" | "yq" | "base64"
            | "zcat" | "gzcat"
    )
}

fn is_shell_rw_cmd(cmd: &str) -> bool {
    is_shell_stdout_only_read_cmd(cmd)
        || matches!(
            cmd,
            "awk" | "gawk" | "mawk" | "sed"
                | "source" | "."
                | "tee" | "cp" | "mv" | "install" | "rsync" | "scp" | "sftp"
                | "curl" | "wget"
                | "vi" | "vim" | "nvim" | "nano" | "ed" | "ex" | "emacs" | "code" | "subl"
                | "dd" | "patch" | "open" | "plutil" | "defaults" | "sqlite3"
                | "openssl" | "gpg" | "ssh-keygen" | "pbcopy" | "xclip" | "xsel"
                | "tar" | "zip" | "gzip" | "bzip2" | "xz"
                | "python" | "python3" | "node" | "ruby" | "perl" | "php"
                | "sh" | "bash" | "zsh" | "dash" | "fish"
        )
}

fn split_shell_subcommands(cmd: &str) -> Vec<(&str, bool)> {
    let mut out = Vec::new();
    let mut quote: Option<char> = None;
    let mut escaped = false;
    let mut prev_ws = true;
    let mut prev_redir = false;
    let mut in_comment = false;
    let mut piped = false;
    let mut start = 0;
    let mut iter = cmd.char_indices().peekable();
    while let Some((i, c)) = iter.next() {
        if in_comment {
            if c == '\n' {
                in_comment = false;
                prev_ws = true;
                prev_redir = false;
                piped = false;
                start = i + 1;
            }
            continue;
        }
        if escaped {
            escaped = false;
            prev_ws = false;
            prev_redir = false;
            continue;
        }
        if let Some(q) = quote {
            if c == '\\' && q == '"' {
                escaped = true;
            } else if c == q {
                quote = None;
            }
            prev_ws = false;
            prev_redir = false;
            continue;
        }
        match c {
            '\'' | '"' => {
                quote = Some(c);
                prev_ws = false;
                prev_redir = false;
            }
            '\\' => {
                escaped = true;
                prev_ws = false;
                prev_redir = false;
            }
            '#' if prev_ws => {
                out.push((&cmd[start..i], piped));
                in_comment = true;
                start = cmd.len();
                prev_redir = false;
            }
            '\n' | ';' => {
                out.push((&cmd[start..i], piped));
                piped = false;
                start = i + 1;
                prev_ws = true;
                prev_redir = false;
            }
            '|' => {
                out.push((&cmd[start..i], piped));
                if iter.peek().is_some_and(|&(_, nc)| nc == '|') {
                    iter.next();
                    piped = false;
                    start = i + 2;
                } else if iter.peek().is_some_and(|&(_, nc)| nc == '&') {
                    iter.next();
                    piped = true;
                    start = i + 2;
                } else {
                    piped = true;
                    start = i + 1;
                }
                prev_ws = true;
                prev_redir = false;
            }
            '&' => {
                if iter.peek().is_some_and(|&(_, nc)| nc == '&') {
                    out.push((&cmd[start..i], piped));
                    iter.next();
                    piped = false;
                    start = i + 2;
                    prev_ws = true;
                } else if prev_redir || iter.peek().is_some_and(|&(_, nc)| nc == '>') {
                    prev_ws = false;
                } else {
                    out.push((&cmd[start..i], piped));
                    piped = false;
                    start = i + 1;
                    prev_ws = true;
                }
                prev_redir = false;
            }
            '>' | '<' => {
                prev_ws = false;
                prev_redir = true;
            }
            c if c.is_ascii_whitespace() => {
                prev_ws = true;
                prev_redir = false;
            }
            _ => {
                prev_ws = false;
                prev_redir = false;
            }
        }
    }
    if !in_comment && start < cmd.len() {
        out.push((&cmd[start..], piped));
    }
    out
}

fn split_shell_tokens(s: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut cur = String::new();
    let mut quote: Option<char> = None;
    let mut escaped = false;
    let mut in_tok = false;
    for c in s.chars() {
        if escaped {
            cur.push(c);
            escaped = false;
            in_tok = true;
            continue;
        }
        if let Some(q) = quote {
            if c == '\\' && q == '"' {
                escaped = true;
            } else if c == q {
                quote = None;
            } else {
                cur.push(c);
            }
            in_tok = true;
            continue;
        }
        match c {
            '\'' | '"' => {
                quote = Some(c);
                in_tok = true;
            }
            '\\' => {
                escaped = true;
                in_tok = true;
            }
            c if c.is_ascii_whitespace() => {
                if in_tok {
                    out.push(std::mem::take(&mut cur));
                    in_tok = false;
                }
            }
            _ => {
                cur.push(c);
                in_tok = true;
            }
        }
    }
    if in_tok {
        out.push(cur);
    }
    out
}

fn is_pattern_only_piped_filter(base: &str, args: &[String]) -> bool {
    let is_grep = matches!(base, "grep" | "egrep" | "fgrep" | "rg" | "ag" | "ack");
    let is_awk_sed = matches!(base, "awk" | "gawk" | "mawk" | "sed");
    if !is_grep && !is_awk_sed {
        return false;
    }
    let mut end_of_opts = false;
    let mut has_explicit_pattern = false;
    let mut positional = 0usize;
    let mut i = 0;
    while i < args.len() {
        let arg = args[i].as_str();
        if !end_of_opts && arg == "--" {
            end_of_opts = true;
            i += 1;
            continue;
        }
        if !end_of_opts && arg.starts_with('-') && arg != "-" {
            if arg == "-f" || arg == "--file" {
                if let Some(val) = args.get(i + 1) {
                    if secret_path().is_match(val) {
                        return false;
                    }
                }
                has_explicit_pattern = true;
                i += 2;
                continue;
            }
            if let Some(val) = arg.strip_prefix("--file=") {
                if secret_path().is_match(val) {
                    return false;
                }
                has_explicit_pattern = true;
                i += 1;
                continue;
            }
            if arg == "-e" || (is_grep && arg == "--regexp") || (is_awk_sed && arg == "--expression") {
                has_explicit_pattern = true;
                i += 2;
                continue;
            }
            if (is_grep && arg.starts_with("--regexp=")) || (is_awk_sed && arg.starts_with("--expression=")) {
                has_explicit_pattern = true;
                i += 1;
                continue;
            }
            let takes_val = if is_grep {
                matches!(arg, "-m" | "-A" | "-B" | "-C" | "-g" | "-t" | "--max-count" | "--after-context" | "--before-context" | "--context" | "--glob" | "--type")
            } else {
                matches!(arg, "-F" | "-v")
            };
            i += if takes_val { 2 } else { 1 };
            continue;
        }
        positional += 1;
        i += 1;
    }
    if has_explicit_pattern { positional == 0 } else { positional <= 1 }
}

fn tidy_normalize(s: &str) -> String {
    let h = home();
    let mut t = pem_private_key().replace_all(s, "[masked]").to_string();
    t = secret_value().replace_all(&t, "[masked]").to_string();
    t = mask_credentials(&t);
    if !h.is_empty() {
        t = t.replace(&h, "~");
    }
    t.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn tidy_window(t: &str, span: Option<(usize, usize)>) -> String {
    let chars: Vec<char> = t.chars().collect();
    if chars.len() <= 96 {
        return t.to_string();
    }
    let Some((m_start, m_end)) = span else {
        return format!("{}…", chars[..95].iter().collect::<String>());
    };
    let mc_start = t[..m_start].chars().count();
    let mc_end = t[..m_end].chars().count();
    if mc_end <= 95 {
        return format!("{}…", chars[..95].iter().collect::<String>());
    }
    let mut prefix_len = 28.min(mc_start);
    while prefix_len > 0 && !chars[prefix_len].is_whitespace() && prefix_len > 12 {
        prefix_len -= 1;
    }
    let prefix: String = chars[..prefix_len].iter().collect::<String>().trim_end().to_string();
    let prefix_chars = prefix.chars().count();
    let budget = 96usize.saturating_sub(prefix_chars + 3);
    let match_len = mc_end.saturating_sub(mc_start);
    let win_start = if match_len >= budget {
        mc_start
    } else {
        let pad = (budget - match_len) / 2;
        mc_start.saturating_sub(pad).max(prefix_chars)
    };
    let max_end = (win_start + budget).min(chars.len());
    let needs_trail = max_end < chars.len();
    let win_end = if needs_trail { max_end.saturating_sub(1).max(mc_end.min(max_end)) } else { max_end };
    let window: String = chars[win_start..win_end].iter().collect::<String>().trim_start().to_string();
    if needs_trail {
        format!("{prefix} … {window}…")
    } else {
        format!("{prefix} … {window}")
    }
}

fn tidy_secret_hit(s: &str) -> String {
    let t = tidy_normalize(s);
    let span = secret_path()
        .find(&t)
        .or_else(|| keychain_cmd().find(&t))
        .or_else(|| keychain_array_cmd().find(&t))
        .or_else(|| secret_print_span().find(&t))
        .map(|m| (m.start(), m.end()));
    tidy_window(&t, span)
}

fn tidy_secret_leak(s: &str) -> String {
    let t = tidy_normalize(s);
    let span = t.find("[masked]").map(|i| (i, i + "[masked]".len()));
    tidy_window(&t, span)
}

fn tidy_destructive_hit(s: &str) -> String {
    let t = tidy_normalize(s);
    let span = destructive().find(&t).map(|m| (m.start(), m.end()));
    tidy_window(&t, span)
}

fn shell_secret_leak(cmd: &str) -> Option<String> {
    for (raw_sub, _) in split_shell_subcommands(cmd) {
        let sub = raw_sub.trim();
        if sub.is_empty() || secrets(sub).next().is_none() {
            continue;
        }
        let tokens = split_shell_tokens(sub);
        let mut idx = 0;
        let mut env_has_secret = false;
        let mut cmd_tok: Option<String> = None;
        while idx < tokens.len() {
            let unquoted = tokens[idx].trim_matches(['(', ')']);
            if unquoted.is_empty() || matches!(unquoted, "do" | "then" | "else" | "elif" | "while" | "until" | "if" | "!" | "{") {
                idx += 1;
                continue;
            }
            if unquoted.contains('=') && !unquoted.starts_with('=') && !unquoted.starts_with('-') {
                if secrets(unquoted).next().is_some() {
                    env_has_secret = true;
                }
                idx += 1;
                continue;
            }
            let base = unquoted.rsplit('/').next().unwrap_or(unquoted).to_ascii_lowercase();
            if matches!(base.as_str(), "sudo" | "env" | "command" | "nohup" | "time" | "nice" | "timeout" | "xargs" | "builtin" | "exec") {
                idx += 1;
                while idx < tokens.len() && tokens[idx].starts_with('-') {
                    idx += 1;
                }
                if base == "timeout" && idx < tokens.len() && tokens[idx].chars().next().is_some_and(|c| c.is_ascii_digit()) {
                    idx += 1;
                }
                continue;
            }
            cmd_tok = Some(base);
            break;
        }
        if !env_has_secret {
            if let Some(base) = cmd_tok.as_deref() {
                if matches!(base, "gitleaks" | "trufflehog" | "sed" | "grep" | "egrep" | "fgrep" | "rg" | "ag" | "ack" | "awk" | "gawk" | "mawk") {
                    continue;
                }
            }
        }
        return Some(sub.to_string());
    }
    None
}

fn next_arg_index(args: &[String], start: usize) -> usize {
    if start >= args.len() {
        return args.len();
    }
    let mut paren_depth = 0usize;
    let mut in_backtick = false;
    let mut i = start;
    while i < args.len() {
        let bytes = args[i].as_bytes();
        let mut p = 0;
        while p < bytes.len() {
            if bytes[p] == b'`' {
                in_backtick = !in_backtick;
                p += 1;
            } else if bytes[p] == b'$' && p + 1 < bytes.len() && bytes[p + 1] == b'(' {
                paren_depth += 1;
                p += 2;
            } else if bytes[p] == b'(' && paren_depth > 0 {
                paren_depth += 1;
                p += 1;
            } else if bytes[p] == b')' && paren_depth > 0 {
                paren_depth -= 1;
                p += 1;
            } else {
                p += 1;
            }
        }
        i += 1;
        if paren_depth == 0 && !in_backtick {
            break;
        }
    }
    i
}

fn redirection_skip(tok: &str) -> usize {
    let digits = tok.bytes().take_while(|b| b.is_ascii_digit()).count();
    let rest = &tok[digits..];
    if digits == 0 {
        for op in ["&>>", "&>"] {
            if rest == op {
                return 2;
            }
            if rest.starts_with(op) {
                return 1;
            }
        }
    }
    for op in ["<<<", "<<-", "<<", ">>", ">|", ">&", "<&", "<>", ">", "<"] {
        if rest == op {
            return 2;
        }
        if rest.starts_with(op) {
            return 1;
        }
    }
    0
}

fn is_truncate_destructive_size(val: &str) -> bool {
    let s = val.trim();
    if s.is_empty() || s.starts_with('+') || s.starts_with('>') || s.starts_with('%') {
        return false;
    }
    let (explicit_shrink, rest) = if let Some(r) = s.strip_prefix('-') {
        (true, r)
    } else if let Some(r) = s.strip_prefix('<') {
        (false, r)
    } else {
        (false, s)
    };
    let num_end = rest.bytes().take_while(|b| b.is_ascii_digit()).count();
    if num_end == 0 {
        return false;
    }
    let num = &rest[..num_end];
    let unit = rest[num_end..].to_ascii_lowercase();
    let valid_unit = matches!(
        unit.as_str(),
        "" | "b" | "k" | "kb" | "kib" | "m" | "mb" | "mib" | "g" | "gb" | "gib"
            | "t" | "tb" | "tib" | "p" | "pb" | "pib" | "e" | "eb" | "eib"
    );
    if !valid_unit {
        return false;
    }
    let is_zero = num.bytes().all(|b| b == b'0');
    if explicit_shrink { !is_zero } else { is_zero }
}

const GIT_PUSH_VALUE_OPTS: [&str; 5] = ["-o", "--push-option", "--repo", "--receive-pack", "--exec"];

/// `--help` / `-h` before `--`: git only prints usage.
fn git_asks_help(subcmd: &str, args: &[String]) -> bool {
    let mut i = 0;
    while i < args.len() {
        match args[i].trim_end_matches(')') {
            "--" => break,
            "--help" | "-h" => return true,
            a if subcmd == "push" && GIT_PUSH_VALUE_OPTS.contains(&a) => i += 1,
            _ => {}
        }
        i += 1;
    }
    false
}

fn is_destructive_cmd(base: &str, args: &[String], under_sudo: bool) -> bool {
    match base {
        "rm" => {
            if under_sudo {
                return !args
                    .iter()
                    .take_while(|a| a.trim_end_matches(')') != "--")
                    .any(|a| matches!(a.trim_end_matches(')'), "--help" | "--version"));
            }
            args.iter().take_while(|a| *a != "--").any(|a| {
                let a = a.trim_end_matches(')');
                a == "--recursive" || (a.starts_with('-') && !a.starts_with("--") && a.contains(['r', 'R']))
            })
        }
        "git" => {
            let mut g = 0;
            let mut git_help = false;
            while g < args.len() && args[g].starts_with('-') {
                let opt = args[g].as_str();
                if opt == "--help" || opt == "-h" {
                    git_help = true;
                }
                let takes_val = matches!(opt, "-C" | "-c" | "--git-dir" | "--work-tree" | "--namespace" | "--config-env");
                g += if takes_val { 2 } else { 1 };
            }
            let Some(subcmd) = args.get(g).map(|s| s.to_ascii_lowercase()) else {
                return false;
            };
            let subargs = &args[g + 1..];
            if matches!(subcmd.as_str(), "reset" | "clean" | "push" | "checkout" | "restore" | "branch" | "stash")
                && (git_help || git_asks_help(&subcmd, subargs))
            {
                return false;
            }
            match subcmd.as_str() {
                "reset" => subargs.iter().any(|a| a == "--hard"),
                "push" => {
                    let mut after_dd = false;
                    let mut hit = false;
                    let mut dry = false;
                    let mut i = 0;
                    while i < subargs.len() {
                        let a = subargs[i].as_str();
                        if !after_dd && a == "--" {
                            after_dd = true;
                            i += 1;
                            continue;
                        }
                        if !after_dd && a.starts_with('-') && a != "-" {
                            if GIT_PUSH_VALUE_OPTS.contains(&a) {
                                i += 2;
                                continue;
                            }
                            if a == "--force" || a.starts_with("--force-") || a == "--delete" {
                                hit = true;
                            } else if a.trim_end_matches(')') == "--dry-run" {
                                dry = true;
                            } else if a == "--no-dry-run" {
                                dry = false;
                            } else if !a.starts_with("--") {
                                // `-o` takes the rest of the bundle, or the next argument, as its value.
                                let (flags, value) = a[1..].split_once('o').map_or((&a[1..], None), |(f, v)| (f, Some(v)));
                                hit |= flags.contains('f') || flags.contains('d');
                                dry |= flags.contains('n');
                                if value == Some("") {
                                    i += 1;
                                }
                            }
                            i += 1;
                            continue;
                        }
                        if a.len() > 1 && (a.starts_with('+') || a.starts_with(':')) {
                            hit = true;
                        }
                        i += 1;
                    }
                    hit && !dry
                }
                "clean" => {
                    let mut force = false;
                    let mut dry = false;
                    let mut i = 0;
                    while i < subargs.len() {
                        let a = subargs[i].trim_end_matches(')');
                        if a == "--" {
                            break;
                        }
                        if a == "--force" {
                            force = true;
                        } else if a == "--dry-run" {
                            dry = true;
                        } else if a == "--no-dry-run" {
                            dry = false;
                        } else if a == "--exclude" {
                            i += 1;
                        } else if a.starts_with('-') && !a.starts_with("--") {
                            // `-e` takes the rest of the bundle, or the next argument, as its pattern.
                            let (flags, value) = a[1..].split_once('e').map_or((&a[1..], None), |(f, v)| (f, Some(v)));
                            force |= flags.contains('f');
                            dry |= flags.contains('n');
                            if value == Some("") {
                                i += 1;
                            }
                        }
                        i += 1;
                    }
                    force && !dry
                }
                "checkout" => {
                    let mut after_dd = false;
                    let mut i = 0;
                    while i < subargs.len() {
                        let a = subargs[i].as_str();
                        if !after_dd && a == "--" {
                            after_dd = true;
                            i += 1;
                            continue;
                        }
                        if !after_dd && a.starts_with('-') && a != "-" {
                            if matches!(a, "-b" | "-B" | "--orphan" | "--conflict" | "-U" | "--unified" | "--inter-hunk-context" | "--pathspec-from-file") {
                                i += 2;
                                continue;
                            }
                            let flag = a.trim_end_matches(')');
                            // `-bfix` attaches the branch name: letters after b/B are not flags.
                            if flag == "--force" || (!flag.starts_with("--") && flag.split(['b', 'B']).next().is_some_and(|f| f.contains('f'))) {
                                return true;
                            }
                            i += 1;
                            continue;
                        }
                        if a == "." || a == "./" {
                            return true;
                        }
                        i += 1;
                    }
                    false
                }
                "restore" => {
                    let mut staged = false;
                    let mut worktree = false;
                    let mut has_path = false;
                    let mut after_dd = false;
                    let mut i = 0;
                    while i < subargs.len() {
                        let a = subargs[i].trim_end_matches(')');
                        if !after_dd && a == "--" {
                            after_dd = true;
                            i += 1;
                            continue;
                        }
                        if !after_dd && a.starts_with('-') && a != "-" {
                            if a == "--staged" {
                                staged = true;
                            } else if a == "--worktree" {
                                worktree = true;
                            } else if matches!(a, "-s" | "--source" | "--conflict") {
                                i += 2;
                                continue;
                            } else if !a.starts_with("--") {
                                for ch in a[1..].chars() {
                                    match ch {
                                        'S' => staged = true,
                                        'W' => worktree = true,
                                        's' => break,
                                        _ => {}
                                    }
                                }
                            }
                            i += 1;
                            continue;
                        }
                        has_path = true;
                        i += 1;
                    }
                    (worktree || !staged) && has_path
                }
                "branch" => {
                    let mut del = false;
                    let mut force = false;
                    for a in subargs.iter().take_while(|a| a.as_str() != "--") {
                        let a = a.as_str();
                        if a == "--delete" {
                            del = true;
                        } else if a == "--force" {
                            force = true;
                        } else if a.starts_with('-') && !a.starts_with("--") && a.len() > 1 {
                            if a[1..].contains('D') {
                                return true;
                            }
                            if a[1..].contains('d') {
                                del = true;
                            }
                            if a[1..].contains('f') {
                                force = true;
                            }
                        }
                    }
                    del && force
                }
                "stash" => subargs.first().is_some_and(|a| matches!(a.as_str(), "clear" | "drop")),
                "switch" => {
                    if git_help {
                        return false;
                    }
                    let mut discard = false;
                    let mut i = 0;
                    while i < subargs.len() {
                        let a = subargs[i].trim_end_matches(')');
                        if a == "--" {
                            break;
                        }
                        if a == "--help" || a == "-h" {
                            return false;
                        }
                        if a == "--discard-changes" || a == "--force" {
                            discard = true;
                        } else if a == "--no-discard-changes" || a == "--no-force" {
                            discard = false;
                        } else if matches!(a, "-c" | "-C" | "--create" | "--force-create" | "--orphan" | "--conflict") {
                            i = next_arg_index(subargs, i + 1);
                            continue;
                        } else if a.starts_with('-') && !a.starts_with("--") && a.len() > 1 {
                            let mut iter = a[1..].chars().peekable();
                            let mut takes_next = false;
                            while let Some(ch) = iter.next() {
                                match ch {
                                    'h' => return false,
                                    'f' => discard = true,
                                    'c' | 'C' => {
                                        takes_next = iter.peek().is_none();
                                        break;
                                    }
                                    _ => {}
                                }
                            }
                            i = if takes_next { next_arg_index(subargs, i + 1) } else { next_arg_index(subargs, i) };
                            continue;
                        }
                        i = next_arg_index(subargs, i);
                    }
                    discard
                }
                "worktree" => {
                    if git_help || subargs.first().map(|s| s.trim_end_matches(')')) != Some("remove") {
                        return false;
                    }
                    let rest = &subargs[1..];
                    let mut force = false;
                    let mut i = 0;
                    while i < rest.len() {
                        let a = rest[i].trim_end_matches(')');
                        if a == "--" {
                            break;
                        }
                        if a == "--help" || a == "-h" {
                            return false;
                        }
                        if a == "--force" {
                            force = true;
                        } else if a == "--no-force" {
                            force = false;
                        } else if a.starts_with('-') && !a.starts_with("--") && a.len() > 1 {
                            if a[1..].contains('h') {
                                return false;
                            }
                            if a[1..].contains('f') {
                                force = true;
                            }
                        }
                        i = next_arg_index(rest, i);
                    }
                    force
                }
                _ => false,
            }
        }
        "find" => {
            let mut i = 0;
            while i < args.len() {
                let a = args[i].as_str();
                if a == "-delete" {
                    return true;
                }
                if a == "-exec" || a == "-execdir" || a == "-ok" || a == "-okdir" {
                    if (a == "-exec" || a == "-execdir")
                        && args.get(i + 1).is_some_and(|cmd| {
                            cmd.rsplit('/').next().unwrap_or(cmd.as_str()).eq_ignore_ascii_case("rm")
                        })
                    {
                        return true;
                    }
                    i += 2;
                    while i < args.len() {
                        if args[i].as_str() == ";" || (args[i].as_str() == "+" && args.get(i - 1).is_some_and(|p| p.as_str() == "{}")) {
                            i += 1;
                            break;
                        }
                        i += 1;
                    }
                    continue;
                }
                let takes_val = matches!(
                    a,
                    "-name" | "-iname" | "-path" | "-ipath" | "-wholename" | "-iwholename"
                        | "-lname" | "-ilname" | "-regex" | "-iregex" | "-regextype"
                        | "-type" | "-xtype" | "-size" | "-perm" | "-flags" | "-fstype"
                        | "-mtime" | "-atime" | "-ctime" | "-mmin" | "-amin" | "-cmin"
                        | "-Btime" | "-Bmin" | "-newer" | "-anewer" | "-cnewer" | "-Bnewer"
                        | "-user" | "-group" | "-uid" | "-gid" | "-inum" | "-links"
                        | "-maxdepth" | "-mindepth" | "-samefile" | "-context"
                        | "-printf" | "-fprintf" | "-fprint" | "-fprint0" | "-fls"
                );
                i += if takes_val { 2 } else { 1 };
            }
            false
        }
        "rsync" => {
            let (mut delete, mut dry) = (false, false);
            for a in args.iter().take_while(|a| *a != "--") {
                let a = a.trim_end_matches(')');
                delete |= a == "--del" || a.starts_with("--delete");
                // `-e` takes the rest of the bundle as its value.
                dry |= a == "--dry-run" || (a.starts_with('-') && !a.starts_with("--") && a[1..].split('e').next().is_some_and(|f| f.contains('n')));
            }
            delete && !dry
        }
        "aws" => {
            let has = |f: &str| args.iter().any(|a| a.trim_end_matches(')') == f);
            args.windows(2).any(|w| w[0] == "s3" && w[1] == "rm") && has("--recursive") && !has("--dryrun") && !has("--help")
        }
        "diskutil" => args.iter().find(|a| !a.starts_with('-')).is_some_and(|verb| {
            let v = verb.to_ascii_lowercase();
            v.starts_with("erase") || v == "partitiondisk"
        }),
        "truncate" => {
            let mut has_ref = false;
            let mut destructive_size = false;
            let mut i = 0;
            while i < args.len() {
                let a = args[i].trim_end_matches(')');
                if a == "--" {
                    break;
                }
                if a == "--help" || a == "-h" || a == "--version" {
                    return false;
                }
                if a == "-r" || a == "--reference" {
                    has_ref = true;
                    i = next_arg_index(args, i + 1);
                    continue;
                }
                if a.starts_with("--reference=") {
                    has_ref = true;
                    i = next_arg_index(args, i);
                    continue;
                }
                if a == "-s" || a == "--size" {
                    if let Some(val) = args.get(i + 1) {
                        destructive_size = is_truncate_destructive_size(val.trim_end_matches(')'));
                    }
                    i = next_arg_index(args, i + 1);
                    continue;
                }
                if let Some(val) = a.strip_prefix("--size=") {
                    destructive_size = is_truncate_destructive_size(val);
                    i = next_arg_index(args, i);
                    continue;
                }
                if a.starts_with('-') && !a.starts_with("--") && a.len() > 1 {
                    let rest = &a[1..];
                    let mut takes_next = false;
                    for (idx, ch) in rest.char_indices() {
                        match ch {
                            'h' => return false,
                            'r' => {
                                has_ref = true;
                                takes_next = idx + ch.len_utf8() == rest.len();
                                break;
                            }
                            's' => {
                                let after = &rest[idx + ch.len_utf8()..];
                                if after.is_empty() {
                                    if let Some(val) = args.get(i + 1) {
                                        destructive_size = is_truncate_destructive_size(val.trim_end_matches(')'));
                                    }
                                    takes_next = true;
                                } else {
                                    destructive_size = is_truncate_destructive_size(after);
                                }
                                break;
                            }
                            _ => {}
                        }
                    }
                    i = if takes_next { next_arg_index(args, i + 1) } else { next_arg_index(args, i) };
                    continue;
                }
                i = next_arg_index(args, i);
            }
            !has_ref && destructive_size
        }
        "shred" => {
            let mut has_arg = false;
            let mut i = 0;
            while i < args.len() {
                let a = args[i].trim_end_matches(')');
                if a == "--" {
                    let mut k = i + 1;
                    while k < args.len() {
                        let skip = redirection_skip(args[k].trim_end_matches(')'));
                        if skip == 2 {
                            k = next_arg_index(args, k + 1);
                        } else if skip == 1 {
                            k = next_arg_index(args, k);
                        } else {
                            has_arg = true;
                            break;
                        }
                    }
                    break;
                }
                let redir = redirection_skip(a);
                if redir == 2 {
                    i = next_arg_index(args, i + 1);
                    continue;
                }
                if redir == 1 {
                    i = next_arg_index(args, i);
                    continue;
                }
                has_arg = true;
                if a.starts_with('-') && a != "-" {
                    if a == "--help" || a == "-h" || a == "--version" {
                        return false;
                    }
                    if matches!(a, "-n" | "--iterations" | "-s" | "--size" | "--random-source") {
                        i = next_arg_index(args, i + 1);
                        continue;
                    }
                    if !a.starts_with("--") {
                        let rest = &a[1..];
                        let mut takes_next = false;
                        for (idx, ch) in rest.char_indices() {
                            match ch {
                                'h' => return false,
                                'n' | 's' => {
                                    takes_next = idx + ch.len_utf8() == rest.len();
                                    break;
                                }
                                _ => {}
                            }
                        }
                        i = if takes_next { next_arg_index(args, i + 1) } else { next_arg_index(args, i) };
                        continue;
                    }
                }
                i = next_arg_index(args, i);
            }
            has_arg
        }
        "docker" => {
            let mut i = 0;
            while i < args.len() && args[i].starts_with('-') {
                let a = args[i].trim_end_matches(')');
                if a == "--help" || a == "-h" || a == "-v" || a == "--version" {
                    return false;
                }
                let takes_val = matches!(
                    a,
                    "--config" | "-c" | "--context" | "-H" | "--host" | "-l" | "--log-level"
                        | "--tlscacert" | "--tlscert" | "--tlskey"
                );
                if !takes_val
                    && !a.starts_with("--")
                    && a.len() > 1
                    && !a.starts_with("-c")
                    && !a.starts_with("-H")
                    && !a.starts_with("-l")
                    && a[1..].contains('h')
                {
                    return false;
                }
                i = if takes_val { next_arg_index(args, i + 1) } else { next_arg_index(args, i) };
            }
            let Some(cmd1) = args.get(i).map(|s| s.trim_end_matches(')').to_ascii_lowercase()) else {
                return false;
            };
            let Some(cmd2) = args.get(i + 1).map(|s| s.trim_end_matches(')').to_ascii_lowercase()) else {
                return false;
            };
            let matched = matches!(
                (cmd1.as_str(), cmd2.as_str()),
                ("system", "prune") | ("volume", "prune" | "rm" | "remove")
            );
            if !matched {
                return false;
            }
            let mut j = i + 2;
            while j < args.len() {
                let a = args[j].trim_end_matches(')');
                if a == "--" {
                    break;
                }
                if a == "--help" || a == "-h" {
                    return false;
                }
                if a == "--filter" {
                    j = next_arg_index(args, j + 1);
                    continue;
                }
                if a.starts_with('-') && !a.starts_with("--") && a.len() > 1 && a[1..].contains('h') {
                    return false;
                }
                j = next_arg_index(args, j);
            }
            true
        }
        "kubectl" => {
            let mut i = 0;
            while i < args.len() && args[i].starts_with('-') {
                let a = args[i].trim_end_matches(')');
                if a == "--help" || a == "-h" || a == "--dry-run" {
                    return false;
                }
                if let Some(v) = a.strip_prefix("--dry-run=") {
                    if !v.is_empty() && !v.eq_ignore_ascii_case("none") && !v.eq_ignore_ascii_case("false") {
                        return false;
                    }
                    i = next_arg_index(args, i);
                    continue;
                }
                let takes_val = matches!(
                    a,
                    "-n" | "--namespace" | "--context" | "--cluster" | "--user" | "--kubeconfig"
                        | "-s" | "--server" | "--token" | "--as" | "--as-group" | "--as-uid"
                        | "--cache-dir" | "--certificate-authority" | "--client-certificate"
                        | "--client-key" | "--tls-server-name" | "--request-timeout"
                        | "--profile" | "--profile-output" | "--kuberc" | "--username" | "--password"
                        | "-v" | "--v" | "--vmodule" | "--log-flush-frequency"
                );
                i = if takes_val { next_arg_index(args, i + 1) } else { next_arg_index(args, i) };
            }
            if args.get(i).map(|s| s.trim_end_matches(')').to_ascii_lowercase()).as_deref() != Some("delete") {
                return false;
            }
            let subargs = &args[i + 1..];
            let mut j = 0;
            while j < subargs.len() {
                let a = subargs[j].trim_end_matches(')');
                if a == "--" {
                    break;
                }
                if a == "--help" || a == "-h" || a == "--dry-run" {
                    return false;
                }
                if let Some(v) = a.strip_prefix("--dry-run=") {
                    if !v.is_empty() && !v.eq_ignore_ascii_case("none") && !v.eq_ignore_ascii_case("false") {
                        return false;
                    }
                    j = next_arg_index(subargs, j);
                    continue;
                }
                if matches!(
                    a,
                    "-n" | "--namespace" | "--context" | "--cluster" | "--user" | "--kubeconfig"
                        | "-s" | "--server" | "--token" | "-f" | "--filename" | "-k" | "--kustomize"
                        | "-l" | "--selector" | "--field-selector" | "-o" | "--output"
                        | "--grace-period" | "--timeout" | "--raw"
                        | "--as" | "--as-group" | "--as-uid" | "--request-timeout"
                ) {
                    j = next_arg_index(subargs, j + 1);
                    continue;
                }
                if a.starts_with('-') && !a.starts_with("--") && a.len() > 1 {
                    let rest = &a[1..];
                    let mut takes_next = false;
                    for (idx, ch) in rest.char_indices() {
                        match ch {
                            'h' => return false,
                            'n' | 's' | 'f' | 'k' | 'l' | 'o' | 'v' => {
                                takes_next = idx + ch.len_utf8() == rest.len();
                                break;
                            }
                            _ => {}
                        }
                    }
                    j = if takes_next { next_arg_index(subargs, j + 1) } else { next_arg_index(subargs, j) };
                    continue;
                }
                j = next_arg_index(subargs, j);
            }
            true
        }
        "terraform" => {
            let mut i = 0;
            while i < args.len() && args[i].starts_with('-') {
                let a = args[i].trim_end_matches(')');
                if matches!(a, "-h" | "-help" | "--help" | "-version" | "--version") {
                    return false;
                }
                i = if a == "-chdir" { next_arg_index(args, i + 1) } else { next_arg_index(args, i) };
            }
            let Some(subcmd) = args.get(i).map(|s| s.trim_end_matches(')').to_ascii_lowercase()) else {
                return false;
            };
            if !matches!(subcmd.as_str(), "destroy" | "apply") {
                return false;
            }
            let mut destroy = subcmd == "destroy";
            let mut j = i + 1;
            while j < args.len() {
                let a = args[j].trim_end_matches(')');
                if a == "--" {
                    break;
                }
                if matches!(a, "-h" | "-help" | "--help") {
                    return false;
                }
                if subcmd == "apply" {
                    if matches!(a, "-destroy" | "--destroy" | "-destroy=true" | "--destroy=true") {
                        destroy = true;
                    } else if matches!(a, "-destroy=false" | "--destroy=false") {
                        destroy = false;
                    }
                }
                let takes_val = matches!(
                    a,
                    "-var" | "-var-file" | "-target" | "-replace" | "-state" | "-state-out"
                        | "-backup" | "-lock-timeout" | "-parallelism"
                );
                j = if takes_val { next_arg_index(args, j + 1) } else { next_arg_index(args, j) };
            }
            destroy
        }
        "gh" => {
            if args.len() >= 2
                && ["repo", "release"].iter().any(|c| args[0].trim_end_matches(')').eq_ignore_ascii_case(c))
                && args[1].trim_end_matches(')').eq_ignore_ascii_case("delete")
            {
                let mut j = 2;
                while j < args.len() {
                    let a = args[j].trim_end_matches(')');
                    if a == "--" {
                        break;
                    }
                    if a == "--help"
                        || a == "-h"
                        || (a.starts_with('-') && !a.starts_with("--") && a.len() > 1 && a[1..].contains('h'))
                    {
                        return false;
                    }
                    j = next_arg_index(args, j);
                }
                return true;
            }
            false
        }
        "chmod" => {
            let mut rec = false;
            let mut mode_777 = false;
            for arg in args {
                if arg == "--" {
                    break;
                }
                if arg == "--recursive" || (arg.starts_with('-') && !arg.starts_with("--") && arg[1..].contains('R')) {
                    rec = true;
                } else if arg == "777" || arg == "0777" {
                    mode_777 = true;
                }
            }
            rec && mode_777
        }
        "dd" => args.iter().any(|a| a.to_ascii_lowercase().starts_with("if=")),
        b if b == "mkfs" || b.starts_with("mkfs.") => true,
        "sqlite3" | "psql" | "mysql" | "mariadb" | "duckdb" => args.iter().any(|a| drop_sql().is_match(a)),
        "launchctl" if under_sudo => {
            let mut i = 0;
            while i < args.len() {
                let a = args[i].trim_end_matches(')');
                let redir = redirection_skip(a);
                if redir == 2 {
                    i = next_arg_index(args, i + 1);
                    continue;
                }
                if redir == 1 {
                    i = next_arg_index(args, i);
                    continue;
                }
                if !a.starts_with('-') {
                    break;
                }
                if a == "-h" || a == "--help" {
                    return false;
                }
                i += 1;
            }
            let Some(sub) = args.get(i).map(|s| s.trim_end_matches(')').to_ascii_lowercase()) else {
                return false;
            };
            let subargs = &args[i + 1..];
            if matches!(sub.as_str(), "asuser" | "bsexec") {
                let Some(id_idx) = first_non_redir_index(subargs) else {
                    return false;
                };
                if matches!(subargs[id_idx].trim_end_matches(')'), "-h" | "--help") {
                    return false;
                }
                let mut cmd_start = next_arg_index(subargs, id_idx);
                if let Some(first_cmd) = first_non_redir_index(&subargs[cmd_start..])
                    .filter(|&k| subargs[cmd_start + k].trim_end_matches(')') == "--")
                {
                    cmd_start = cmd_start + first_cmd + 1;
                }
                return tokens_are_destructive(&subargs[cmd_start..], true);
            }
            if subargs
                .iter()
                .take_while(|a| a.trim_end_matches(')') != "--")
                .any(|a| matches!(a.trim_end_matches(')'), "-h" | "--help"))
            {
                return false;
            }
            match sub.as_str() {
                "list" | "print" | "print-cache" | "print-disabled" | "dumpstate"
                | "dumpjpcategory" | "blame" | "procinfo" | "hostinfo" | "resolveport"
                | "getenv" | "version" | "help" | "error" | "variant" | "plist"
                | "managerpid" | "manageruid" | "managername" | "examine" => false,
                "limit" => count_non_redir_args(subargs) >= 2,
                "umask" => count_non_redir_args(subargs) >= 1,
                _ => true,
            }
        }
        "csrutil" if under_sudo => {
            let mut i = 0;
            while i < args.len() {
                let a = args[i].trim_end_matches(')');
                let redir = redirection_skip(a);
                if redir == 2 {
                    i = next_arg_index(args, i + 1);
                    continue;
                }
                if redir == 1 {
                    i = next_arg_index(args, i);
                    continue;
                }
                if !a.starts_with('-') {
                    break;
                }
                if a == "-h" || a == "--help" {
                    return false;
                }
                i += 1;
            }
            let Some(sub) = args.get(i).map(|s| s.trim_end_matches(')').to_ascii_lowercase()) else {
                return false;
            };
            let subargs = &args[i + 1..];
            if subargs
                .iter()
                .take_while(|a| a.trim_end_matches(')') != "--")
                .any(|a| matches!(a.trim_end_matches(')'), "-h" | "--help"))
            {
                return false;
            }
            match sub.as_str() {
                "status" | "help" => false,
                "authenticated-root" | "netboot" => first_non_redir_index(subargs)
                    .map(|k| subargs[k].trim_end_matches(')').to_ascii_lowercase())
                    .is_some_and(|s| !matches!(s.as_str(), "status" | "list" | "help")),
                _ => true,
            }
        }
        "nvram" if under_sudo => {
            let mut mutating = false;
            let mut after_dd = false;
            let mut i = 0;
            while i < args.len() {
                let a = args[i].trim_end_matches(')');
                if !after_dd && a == "--" {
                    after_dd = true;
                    i += 1;
                    continue;
                }
                let redir = redirection_skip(a);
                if redir == 2 {
                    i = next_arg_index(args, i + 1);
                    continue;
                }
                if redir == 1 {
                    i = next_arg_index(args, i);
                    continue;
                }
                if !after_dd && a.starts_with('-') && a != "-" {
                    if a == "-h" || a == "--help" {
                        return false;
                    }
                    if !a.starts_with("--") {
                        let rest = &a[1..];
                        let mut takes_next = false;
                        for (pos, ch) in rest.char_indices() {
                            match ch {
                                'h' => return false,
                                'c' => mutating = true,
                                'd' | 'f' => {
                                    mutating = true;
                                    takes_next = pos + ch.len_utf8() == rest.len();
                                    break;
                                }
                                _ => {}
                            }
                        }
                        i = if takes_next { next_arg_index(args, i + 1) } else { i + 1 };
                        continue;
                    }
                    i += 1;
                    continue;
                }
                if a.contains('=') && !a.starts_with('=') {
                    mutating = true;
                }
                i += 1;
            }
            mutating
        }
        "dscl" if under_sudo => {
            let mut i = 0;
            while i < args.len() {
                let a = args[i].trim_end_matches(')');
                let redir = redirection_skip(a);
                if redir == 2 {
                    i = next_arg_index(args, i + 1);
                    continue;
                }
                if redir == 1 {
                    i = next_arg_index(args, i);
                    continue;
                }
                if a == "-h" || a == "--help" {
                    return false;
                }
                if !a.starts_with('-') {
                    break;
                }
                let takes_val = matches!(a, "-u" | "-P" | "-f");
                i = if takes_val { next_arg_index(args, i + 1) } else { i + 1 };
            }
            if i >= args.len() {
                return false;
            }
            let rest = &args[i + 1..];
            let Some(cmd_idx) = first_non_redir_index(rest) else {
                return false;
            };
            let c = rest[cmd_idx].trim_end_matches(')').trim_start_matches('-').to_ascii_lowercase();
            !matches!(
                c.as_str(),
                "" | "read" | "readall" | "readpl" | "readpli" | "list" | "ls" | "search" | "cat"
                    | "authonly" | "diff" | "cd" | "pwd" | "help" | "mcxread" | "mcxexport" | "mcxhelp"
            )
        }
        "spctl" if under_sudo => {
            if let Some(k) = first_non_redir_index(args)
                .filter(|&k| args[k].trim_end_matches(')').eq_ignore_ascii_case("kext-consent"))
            {
                let subargs = &args[k + 1..];
                if subargs.iter().any(|a| matches!(a.trim_end_matches(')'), "-h" | "--help")) {
                    return false;
                }
                return first_non_redir_index(subargs)
                    .map(|m| subargs[m].trim_end_matches(')').to_ascii_lowercase())
                    .is_some_and(|s| !matches!(s.as_str(), "status" | "list" | "help"));
            }
            let mut mutating = false;
            let mut i = 0;
            while i < args.len() {
                let a = args[i].trim_end_matches(')');
                if a == "--" {
                    break;
                }
                let redir = redirection_skip(a);
                if redir == 2 {
                    i = next_arg_index(args, i + 1);
                    continue;
                }
                if redir == 1 {
                    i = next_arg_index(args, i);
                    continue;
                }
                if a == "-h" || a == "--help" {
                    return false;
                }
                if matches!(
                    a,
                    "--add" | "--remove" | "--enable" | "--disable"
                        | "--master-enable" | "--master-disable"
                        | "--global-enable" | "--global-disable"
                        | "--reset-default"
                ) {
                    mutating = true;
                    i += 1;
                    continue;
                }
                let takes_val = matches!(
                    a,
                    "-t" | "--type" | "--label" | "--path" | "--requirement"
                        | "--anchor" | "--hash" | "--rule" | "--priority"
                );
                i = if takes_val { next_arg_index(args, i + 1) } else { i + 1 };
            }
            mutating
        }
        "kextload" if under_sudo => {
            let mut has_target = false;
            let mut dry_run = false;
            let mut after_dd = false;
            let mut i = 0;
            while i < args.len() {
                let a = args[i].trim_end_matches(')');
                if !after_dd && a == "--" {
                    after_dd = true;
                    i += 1;
                    continue;
                }
                if !after_dd && a.starts_with('-') && a != "-" {
                    if matches!(a, "-h" | "-help" | "--help") {
                        return false;
                    }
                    if matches!(a, "-n" | "-no-load" | "--no-load") {
                        dry_run = true;
                        i += 1;
                        continue;
                    }
                    if matches!(a, "-b" | "-bundle-id" | "--bundle-id") {
                        if args.get(i + 1).is_some() {
                            has_target = true;
                        }
                        i = next_arg_index(args, i + 1);
                        continue;
                    }
                    if matches!(
                        a,
                        "-a" | "-address" | "-c" | "-d" | "-dependency"
                            | "-r" | "-repository" | "-s" | "-symbols" | "-arch"
                    ) {
                        i = next_arg_index(args, i + 1);
                        continue;
                    }
                    if a.starts_with("--")
                        || a[1..].contains('-')
                        || matches!(a, "-verbose" | "-quiet" | "-interactive" | "-strict" | "-authentic")
                    {
                        i += 1;
                        continue;
                    }
                    let rest = &a[1..];
                    let mut takes_next = false;
                    for (pos, ch) in rest.char_indices() {
                        match ch {
                            'h' => return false,
                            'n' => dry_run = true,
                            'b' => {
                                if pos + ch.len_utf8() < rest.len() || args.get(i + 1).is_some() {
                                    has_target = true;
                                }
                                takes_next = pos + ch.len_utf8() == rest.len();
                                break;
                            }
                            'a' | 'c' | 'd' | 'r' | 's' => {
                                takes_next = pos + ch.len_utf8() == rest.len();
                                break;
                            }
                            _ => {}
                        }
                    }
                    i = if takes_next { next_arg_index(args, i + 1) } else { i + 1 };
                    continue;
                }
                let redir = redirection_skip(a);
                if redir == 2 {
                    i = next_arg_index(args, i + 1);
                    continue;
                }
                if redir == 1 {
                    i = next_arg_index(args, i);
                    continue;
                }
                has_target = true;
                i += 1;
            }
            has_target && !dry_run
        }
        "sh" | "bash" | "zsh" | "dash" => {
            let mut i = 0;
            while i < args.len() {
                let a = if under_sudo { args[i].trim_start_matches(['\n', '\r']) } else { args[i].as_str() };
                if a.starts_with('-') && !a.starts_with("--") && a[1..].contains('c') {
                    let script_idx = if under_sudo { skip_line_cont(args, i + 1) } else { i + 1 };
                    return args.get(script_idx).is_some_and(|script| shell_destructive_cmd_with(script, under_sudo).is_some());
                }
                i += 1;
            }
            false
        }
        _ => false,
    }
}

fn is_line_continuation_tok(tok: &str) -> bool {
    !tok.is_empty() && tok.bytes().all(|b| b == b'\n' || b == b'\r')
}

fn skip_line_cont(tokens: &[String], mut idx: usize) -> usize {
    while idx < tokens.len() && is_line_continuation_tok(&tokens[idx]) {
        idx += 1;
    }
    idx
}

fn count_non_redir_args(args: &[String]) -> usize {
    let mut count = 0;
    let mut i = 0;
    while i < args.len() {
        let a = args[i].trim_end_matches(')');
        let redir = redirection_skip(a);
        if redir == 2 {
            i = next_arg_index(args, i + 1);
            continue;
        }
        if redir == 1 {
            i = next_arg_index(args, i);
            continue;
        }
        count += 1;
        i = next_arg_index(args, i);
    }
    count
}

fn first_non_redir_index(args: &[String]) -> Option<usize> {
    let mut i = 0;
    while i < args.len() {
        let a = args[i].trim_end_matches(')');
        let redir = redirection_skip(a);
        if redir == 2 {
            i = next_arg_index(args, i + 1);
            continue;
        }
        if redir == 1 {
            i = next_arg_index(args, i);
            continue;
        }
        return Some(i);
    }
    None
}

fn skip_sudo_options(tokens: &[String], idx: &mut usize) -> bool {
    while *idx < tokens.len() {
        let raw = tokens[*idx].trim_start_matches(['\n', '\r']);
        if raw.is_empty() {
            *idx += 1;
            continue;
        }
        let a = raw.trim_end_matches(')');
        if a == "--" {
            *idx += 1;
            return true;
        }
        let redir = redirection_skip(a);
        if redir == 2 {
            *idx = next_arg_index(tokens, skip_line_cont(tokens, *idx + 1));
            continue;
        }
        if redir == 1 {
            *idx = next_arg_index(tokens, *idx);
            continue;
        }
        if a.contains('=') && !a.starts_with('=') && !a.starts_with('-') {
            *idx = next_arg_index(tokens, *idx);
            continue;
        }
        if !a.starts_with('-') || a == "-" {
            return true;
        }
        if let Some(long) = a.strip_prefix("--") {
            let (name, has_eq) = match long.split_once('=') {
                Some((n, _)) => (n, true),
                None => (long, false),
            };
            if matches!(name, "validate" | "list" | "remove-timestamp" | "version" | "help" | "edit") {
                return false;
            }
            let takes_val = !has_eq
                && matches!(
                    name,
                    "user" | "group" | "prompt" | "close-from" | "chdir" | "chroot"
                        | "command-timeout" | "other-user" | "login-class" | "host" | "role" | "type"
                );
            *idx = if takes_val {
                next_arg_index(tokens, skip_line_cont(tokens, *idx + 1))
            } else {
                next_arg_index(tokens, *idx)
            };
            continue;
        }
        let rest = &a[1..];
        let mut takes_next = false;
        for (pos, ch) in rest.char_indices() {
            match ch {
                'v' | 'l' | 'K' | 'V' | 'e' => return false,
                'h' => {
                    if pos + ch.len_utf8() == rest.len() {
                        let next = skip_line_cont(tokens, *idx + 1);
                        let has_host = tokens.get(next).is_some_and(|t| {
                            let n = t.trim_start_matches(['\n', '\r']).trim_end_matches(')');
                            !n.is_empty() && redirection_skip(n) == 0
                        });
                        if !has_host {
                            return false;
                        }
                        takes_next = true;
                    }
                    break;
                }
                'u' | 'g' | 'p' | 'C' | 'D' | 'R' | 'T' | 'U' | 'c' | 'r' | 't' => {
                    takes_next = pos + ch.len_utf8() == rest.len();
                    break;
                }
                _ => {}
            }
        }
        *idx = if takes_next {
            next_arg_index(tokens, skip_line_cont(tokens, *idx + 1))
        } else {
            next_arg_index(tokens, *idx)
        };
    }
    true
}

fn skip_wrapper_options(base: &str, tokens: &[String], idx: &mut usize) {
    while *idx < tokens.len() {
        let raw = tokens[*idx].trim_start_matches(['\n', '\r']);
        if raw.is_empty() {
            *idx += 1;
            continue;
        }
        let a = raw.trim_end_matches(')');
        if a == "--" {
            *idx += 1;
            break;
        }
        let redir = redirection_skip(a);
        if redir == 2 {
            *idx = next_arg_index(tokens, skip_line_cont(tokens, *idx + 1));
            continue;
        }
        if redir == 1 {
            *idx = next_arg_index(tokens, *idx);
            continue;
        }
        if !a.starts_with('-') {
            break;
        }
        if a == "-" {
            *idx += 1;
            continue;
        }
        if let Some(long) = a.strip_prefix("--") {
            let (name, has_eq) = match long.split_once('=') {
                Some((n, _)) => (n, true),
                None => (long, false),
            };
            let takes_val = !has_eq
                && match base {
                    "xargs" => matches!(
                        name,
                        "arg-file" | "delimiter" | "max-args" | "max-procs" | "max-chars" | "process-slot-var"
                    ),
                    "nice" => name == "adjustment",
                    "env" => matches!(
                        name,
                        "unset" | "chdir" | "argv0" | "block-signal" | "default-signal" | "ignore-signal"
                    ),
                    "timeout" => matches!(name, "kill-after" | "signal"),
                    "time" => matches!(name, "format" | "output"),
                    _ => false,
                };
            *idx = if takes_val {
                next_arg_index(tokens, skip_line_cont(tokens, *idx + 1))
            } else {
                next_arg_index(tokens, *idx)
            };
            continue;
        }
        if base == "arch" {
            let takes_next = matches!(a, "-a" | "-d" | "-e");
            *idx = if takes_next {
                next_arg_index(tokens, skip_line_cont(tokens, *idx + 1))
            } else {
                next_arg_index(tokens, *idx)
            };
            continue;
        }
        let rest = &a[1..];
        let mut takes_next = false;
        for (pos, ch) in rest.char_indices() {
            let is_val_opt = match base {
                "xargs" => matches!(ch, 'E' | 'I' | 'J' | 'L' | 'n' | 'P' | 'R' | 'S' | 's' | 'a' | 'd'),
                "nice" => ch == 'n',
                "env" => matches!(ch, 'u' | 'C' | 'P' | 'a'),
                "timeout" => matches!(ch, 'k' | 's'),
                "exec" => ch == 'a',
                "time" => matches!(ch, 'f' | 'o'),
                "caffeinate" => matches!(ch, 't' | 'w'),
                _ => false,
            };
            if is_val_opt {
                takes_next = pos + ch.len_utf8() == rest.len();
                break;
            }
        }
        *idx = if takes_next {
            next_arg_index(tokens, skip_line_cont(tokens, *idx + 1))
        } else {
            next_arg_index(tokens, *idx)
        };
    }
    if base == "timeout" {
        *idx = skip_line_cont(tokens, *idx);
        if *idx < tokens.len() {
            let dur = tokens[*idx].trim_start_matches(['\n', '\r']);
            let is_dur = dur.chars().next().is_some_and(|c| c.is_ascii_digit())
                || (dur.starts_with('.') && dur.as_bytes().get(1).is_some_and(|b| b.is_ascii_digit()));
            if is_dur {
                *idx = next_arg_index(tokens, *idx);
            }
        }
    }
}

fn tokens_are_destructive(tokens: &[String], under_sudo: bool) -> bool {
    let mut idx = 0;
    let mut elevated = under_sudo;
    let mut cmd_tok: Option<String> = None;
    while idx < tokens.len() {
        let mut unquoted = tokens[idx].trim_matches(['(', ')']);
        if elevated {
            unquoted = unquoted.trim_start_matches(['\n', '\r']).trim_matches(['(', ')']);
        }
        if unquoted.is_empty() || matches!(unquoted, "do" | "then" | "else" | "elif" | "while" | "until" | "if" | "!" | "{") {
            idx += 1;
            continue;
        }
        if elevated {
            let redir = redirection_skip(unquoted);
            if redir == 2 {
                idx = next_arg_index(tokens, skip_line_cont(tokens, idx + 1));
                continue;
            }
            if redir == 1 {
                idx = next_arg_index(tokens, idx);
                continue;
            }
        }
        if unquoted.contains('=') && !unquoted.starts_with('=') && !unquoted.starts_with('-') {
            idx = if elevated { next_arg_index(tokens, idx) } else { idx + 1 };
            continue;
        }
        let base = unquoted.rsplit('/').next().unwrap_or(unquoted).to_ascii_lowercase();
        if base == "sudo" {
            idx += 1;
            if !skip_sudo_options(tokens, &mut idx) {
                cmd_tok = None;
                break;
            }
            elevated = true;
            continue;
        }
        if matches!(base.as_str(), "env" | "command" | "nohup" | "time" | "nice" | "timeout" | "xargs" | "builtin" | "exec") {
            idx += 1;
            if elevated {
                skip_wrapper_options(&base, tokens, &mut idx);
            } else {
                while idx < tokens.len() && tokens[idx].starts_with('-') {
                    idx += 1;
                }
                if base == "timeout" && idx < tokens.len() && tokens[idx].chars().next().is_some_and(|c| c.is_ascii_digit()) {
                    idx += 1;
                }
            }
            continue;
        }
        cmd_tok = Some(base);
        idx += 1;
        break;
    }
    if let Some(base) = cmd_tok {
        let rest = &tokens[idx..];
        if elevated && rest.iter().any(|t| t.starts_with('\n') || t.starts_with('\r')) {
            let cleaned: Vec<String> = rest
                .iter()
                .filter(|t| !is_line_continuation_tok(t))
                .map(|t| t.trim_start_matches(['\n', '\r']).to_string())
                .collect();
            return is_destructive_cmd(&base, &cleaned, true);
        }
        return is_destructive_cmd(&base, rest, elevated);
    }
    false
}

fn shell_destructive_cmd(cmd: &str) -> Option<String> {
    shell_destructive_cmd_with(cmd, false)
}

fn shell_destructive_cmd_with(cmd: &str, under_sudo: bool) -> Option<String> {
    for (raw_sub, _) in split_shell_subcommands(cmd) {
        let sub = raw_sub.trim();
        if sub.is_empty() {
            continue;
        }
        let tokens = split_shell_tokens(sub);
        if tokens_are_destructive(&tokens, under_sudo) {
            return Some(sub.to_string());
        }
    }
    None
}

/// The program a simple command runs (past assignments, redirections, sudo and wrappers) and its arguments.
fn command_word(tokens: &[String]) -> Option<(String, &[String])> {
    let mut idx = 0;
    let mut cmd_tok: Option<String> = None;
    while idx < tokens.len() {
        let unquoted = tokens[idx].trim_start_matches(['\n', '\r']).trim_matches(['(', ')']);
        if unquoted.is_empty() || matches!(unquoted, "do" | "then" | "else" | "elif" | "while" | "until" | "if" | "!" | "{") {
            idx += 1;
            continue;
        }
        let redir = redirection_skip(unquoted);
        if redir == 2 {
            idx = next_arg_index(tokens, skip_line_cont(tokens, idx + 1));
            continue;
        }
        if redir == 1 {
            idx = next_arg_index(tokens, idx);
            continue;
        }
        if unquoted.contains('=') && !unquoted.starts_with('=') && !unquoted.starts_with('-') {
            idx = next_arg_index(tokens, idx);
            continue;
        }
        let base = unquoted.rsplit('/').next().unwrap_or(unquoted).to_ascii_lowercase();
        if base == "sudo" {
            idx += 1;
            if !skip_sudo_options(tokens, &mut idx) {
                return None;
            }
            continue;
        }
        if matches!(base.as_str(), "env" | "command" | "nohup" | "time" | "nice" | "timeout" | "xargs" | "builtin" | "exec" | "caffeinate" | "arch") {
            idx += 1;
            skip_wrapper_options(&base, tokens, &mut idx);
            continue;
        }
        cmd_tok = Some(base);
        idx += 1;
        break;
    }
    cmd_tok.map(|base| (base, &tokens[idx..]))
}

/// `network` matches only where the command can reach out: not in what `echo` or `grep` merely print
/// or search for, and not in `curl --help` / `--version`.
fn shell_network_cmd(cmd: &str) -> bool {
    split_shell_subcommands(cmd).into_iter().any(|(sub, _)| {
        let tokens = split_shell_tokens(sub);
        let inert = !sub.contains("$(") && !sub.contains('`') && !sub.contains("<(")
            && command_word(&tokens).is_some_and(|(base, args)| match base.as_str() {
                "echo" | "printf" | "grep" | "egrep" | "fgrep" | "rg" => true,
                "curl" | "wget" => args.first().is_some_and(|a| matches!(a.trim_end_matches(')'), "--help" | "--version")),
                _ => false,
            });
        !inert && network().is_match(&format!("{sub}\n"))
    })
}

fn parse_python_string_at(s: &str, start: usize) -> Option<(String, usize)> {
    let b = s.as_bytes();
    let mut i = start;
    let mut is_raw = false;
    let mut prefix_len = 0usize;
    while i < b.len() && prefix_len < 2 && matches!(b[i], b'r' | b'R' | b'f' | b'F' | b'b' | b'B' | b'u' | b'U') {
        if matches!(b[i], b'r' | b'R') {
            is_raw = true;
        }
        i += 1;
        prefix_len += 1;
    }
    if i >= b.len() || (b[i] != b'\'' && b[i] != b'"') {
        return None;
    }
    let q = b[i];
    let triple = i + 2 < b.len() && b[i + 1] == q && b[i + 2] == q;
    i += if triple { 3 } else { 1 };
    let mut out = String::new();
    let mut chars = s[i..].char_indices();
    while let Some((off, ch)) = chars.next() {
        let pos = i + off;
        if ch == '\\' {
            if let Some((_, next_ch)) = chars.next() {
                if is_raw {
                    out.push('\\');
                    out.push(next_ch);
                } else {
                    match next_ch {
                        'n' => out.push('\n'),
                        'r' => out.push('\r'),
                        't' => out.push('\t'),
                        other => out.push(other),
                    }
                }
            }
            continue;
        }
        if ch as u32 == q as u32 {
            if triple {
                if pos + 2 < b.len() && b[pos + 1] == q && b[pos + 2] == q {
                    return Some((out, pos + 3));
                }
                out.push(ch);
            } else {
                return Some((out, pos + 1));
            }
        } else {
            out.push(ch);
        }
    }
    None
}

fn python_discards_stdout(script: &str) -> bool {
    let bytes = script.as_bytes();
    let needle = b"stdout";
    let mut i = 0;
    while i + needle.len() <= bytes.len() {
        if &bytes[i..i + needle.len()] == needle {
            let left_ok = i == 0 || !(bytes[i - 1].is_ascii_alphanumeric() || bytes[i - 1] == b'_');
            if left_ok {
                let mut j = i + needle.len();
                while j < bytes.len() && bytes[j].is_ascii_whitespace() {
                    j += 1;
                }
                if bytes.get(j) == Some(&b'=') && bytes.get(j + 1) != Some(&b'=') {
                    j += 1;
                    while j < bytes.len() && bytes[j].is_ascii_whitespace() {
                        j += 1;
                    }
                    let rest = &script[j..];
                    let rest_lower = rest.to_ascii_lowercase();
                    if rest_lower.starts_with("subprocess.devnull")
                        || rest_lower.starts_with("devnull")
                        || rest_lower.starts_with("open(os.devnull")
                        || rest_lower.starts_with("open('/dev/null'")
                        || rest_lower.starts_with("open(\"/dev/null\"")
                    {
                        return true;
                    }
                }
            }
        }
        i += 1;
    }
    false
}

fn scan_python_expr_for_keychain(s: &str, start: usize, close: Option<u8>, is_list: bool) -> (bool, usize) {
    let b = s.as_bytes();
    let mut i = start;
    let mut elems: Vec<String> = Vec::new();
    let mut elem_has_content = false;
    let mut elem_is_single_string = false;
    let mut elem_string = String::new();
    let mut elem_tokens_count = 0usize;
    let flush_elem = |elems: &mut Vec<String>,
                      has_content: &mut bool,
                      is_single_str: &mut bool,
                      str_val: &mut String,
                      tok_cnt: &mut usize| {
        if *has_content {
            if *is_single_str && *tok_cnt == 1 {
                elems.push(std::mem::take(str_val));
            } else {
                str_val.clear();
                elems.push("_".to_string());
            }
            *has_content = false;
            *is_single_str = false;
            *tok_cnt = 0;
        }
    };
    while i < b.len() {
        let c = b[i];
        if Some(c) == close {
            flush_elem(&mut elems, &mut elem_has_content, &mut elem_is_single_string, &mut elem_string, &mut elem_tokens_count);
            if elems.len() >= 2
                && (tokens_are_secret_print_cmd(&elems)
                    || (elems[0] == elems[1] && tokens_are_secret_print_cmd(&elems[1..])))
            {
                return (true, i + 1);
            }
            return (false, i + 1);
        }
        if c == b'#' {
            while i < b.len() && b[i] != b'\n' {
                i += 1;
            }
            continue;
        }
        if c.is_ascii_whitespace() {
            i += 1;
            continue;
        }
        if c == b',' && close.is_some() {
            flush_elem(&mut elems, &mut elem_has_content, &mut elem_is_single_string, &mut elem_string, &mut elem_tokens_count);
            i += 1;
            continue;
        }
        if let Some((lit, next_i)) = parse_python_string_at(s, i) {
            if !is_list && shell_has_secret_print_cmd(&lit) {
                return (true, next_i);
            }
            elem_has_content = true;
            elem_tokens_count += 1;
            if elem_tokens_count == 1 {
                elem_is_single_string = true;
                elem_string = lit;
            } else {
                elem_is_single_string = false;
            }
            i = next_i;
            continue;
        }
        if c == b'[' {
            let (hit, next_i) = scan_python_expr_for_keychain(s, i + 1, Some(b']'), true);
            if hit {
                return (true, next_i);
            }
            elem_has_content = true;
            elem_is_single_string = false;
            elem_tokens_count += 1;
            i = next_i;
            continue;
        }
        if c == b'(' {
            let (hit, next_i) = scan_python_expr_for_keychain(s, i + 1, Some(b')'), false);
            if hit {
                return (true, next_i);
            }
            elem_has_content = true;
            elem_is_single_string = false;
            elem_tokens_count += 1;
            i = next_i;
            continue;
        }
        elem_has_content = true;
        elem_is_single_string = false;
        elem_tokens_count += 1;
        i += 1;
    }
    flush_elem(&mut elems, &mut elem_has_content, &mut elem_is_single_string, &mut elem_string, &mut elem_tokens_count);
    if close.is_some() && elems.len() >= 2 && tokens_are_secret_print_cmd(&elems) {
        return (true, i);
    }
    (false, i)
}

fn python_script_has_keychain_read(script: &str) -> bool {
    let lower = script.to_ascii_lowercase();
    if !lower.contains("find-generic-password")
        && !lower.contains("dump-generic-password")
        && !lower.contains("find-internet-password")
        && !lower.contains("dump-internet-password")
        && !lower.contains("dump-keychain")
    {
        return false;
    }
    let has_exec = lower.contains("subprocess")
        || lower.contains("os.system")
        || lower.contains("os.popen")
        || lower.contains("os.exec")
        || lower.contains("os.spawn")
        || lower.contains("os.posix_spawn")
        || lower.contains("pty.spawn")
        || lower.contains("create_subprocess")
        || (lower.contains("from os import")
            && (lower.contains("system")
                || lower.contains("popen")
                || lower.contains("exec")
                || lower.contains("spawn")));
    if !has_exec || python_discards_stdout(script) {
        return false;
    }
    scan_python_expr_for_keychain(script, 0, None, false).0
}

fn is_keychain_subcmd(tok: &str) -> bool {
    let t = tok.trim_end_matches(')');
    t.eq_ignore_ascii_case("find-generic-password")
        || t.eq_ignore_ascii_case("dump-generic-password")
        || t.eq_ignore_ascii_case("find-internet-password")
        || t.eq_ignore_ascii_case("dump-internet-password")
        || t.eq_ignore_ascii_case("dump-keychain")
}

fn has_keychain_mention(s: &str) -> bool {
    keychain_cmd().is_match(s) || keychain_array_cmd().is_match(s)
}

fn is_inert_keychain_wrapper(base: &str, args: &[String]) -> bool {
    if matches!(base, "echo" | "printf" | "grep" | "egrep" | "fgrep" | "rg" | "ag" | "ack") {
        return true;
    }
    if base == "git" {
        let mut g = 0;
        while g < args.len() && args[g].starts_with('-') {
            let opt = args[g].as_str();
            let takes_val = matches!(opt, "-C" | "-c" | "--git-dir" | "--work-tree" | "--namespace" | "--config-env");
            g += if takes_val { 2 } else { 1 };
        }
        if let Some(subcmd) = args.get(g) {
            return matches!(
                subcmd.to_ascii_lowercase().as_str(),
                "commit" | "log" | "show" | "diff" | "grep" | "tag" | "notes" | "shortlog" | "blame" | "status"
            );
        }
    }
    false
}

fn keychain_tokens_ask_help(tokens: &[String]) -> bool {
    let mut found_invocation = false;
    let mut i = 0;
    while i < tokens.len() {
        let base = tokens[i]
            .trim_matches(['(', ')', ';', '{', '}'])
            .rsplit('/')
            .next()
            .unwrap_or("");
        if base.eq_ignore_ascii_case("security") {
            let mut j = i + 1;
            let mut help = false;
            while j < tokens.len() && tokens[j].starts_with('-') {
                let a = tokens[j].trim_end_matches(')');
                if a == "--help" || a == "-h" {
                    help = true;
                }
                j += if a == "-p" { 2 } else { 1 };
            }
            if tokens.get(j).is_some_and(|t| is_keychain_subcmd(t)) {
                found_invocation = true;
                if !help {
                    let asks = tokens[j + 1..]
                        .iter()
                        .take_while(|a| a.trim_end_matches(')') != "--")
                        .any(|a| matches!(a.trim_end_matches(')'), "--help" | "-h"));
                    if !asks {
                        return false;
                    }
                }
                i = j + 1;
                continue;
            }
        }
        i += 1;
    }
    found_invocation
}

fn classify_secret_print_tokens(tokens: &[String]) -> Option<bool> {
    let (base, args) = command_word(tokens)?;
    match base.as_str() {
        "gh" => {
            if args.len() >= 2
                && args[0].trim_end_matches(')').eq_ignore_ascii_case("auth")
                && args[1].trim_end_matches(')').eq_ignore_ascii_case("token")
            {
                return Some(
                    !args[2..]
                        .iter()
                        .take_while(|a| a.trim_end_matches(')') != "--")
                        .any(|a| a.trim_end_matches(')') == "--help"),
                );
            }
            None
        }
        "op" => {
            let mut i = 0;
            while i < args.len() && args[i].starts_with('-') {
                let a = args[i].trim_end_matches(')');
                if a == "--help" || a == "-h" {
                    return Some(false);
                }
                let takes_val = !a.contains('=')
                    && matches!(a, "--account" | "--config" | "--encoding" | "--format" | "--session");
                i += if takes_val { 2 } else { 1 };
            }
            let Some(subcmd) = args.get(i).map(|s| s.trim_end_matches(')')) else {
                return Some(false);
            };
            if subcmd.eq_ignore_ascii_case("read") {
                let subargs = &args[i + 1..];
                if subargs
                    .iter()
                    .take_while(|a| a.trim_end_matches(')') != "--")
                    .any(|a| matches!(a.trim_end_matches(')'), "--help" | "-h"))
                {
                    return Some(false);
                }
                return Some(subargs.iter().any(|a| {
                    let t = a.trim_end_matches(')');
                    t.len() > 5 && t.get(..5).is_some_and(|p| p.eq_ignore_ascii_case("op://"))
                }));
            }
            if subcmd.eq_ignore_ascii_case("run") {
                let mut j = i + 1;
                while j < args.len() {
                    let a = args[j].trim_end_matches(')');
                    if a == "--" {
                        j += 1;
                        break;
                    }
                    if a == "--help" || a == "-h" {
                        return Some(false);
                    }
                    if !a.starts_with('-') {
                        break;
                    }
                    let takes_val = !a.contains('=')
                        && matches!(
                            a,
                            "--env-file" | "--account" | "--config" | "--encoding" | "--format" | "--session"
                        );
                    j += if takes_val { 2 } else { 1 };
                }
                return Some(j < args.len() && tokens_are_secret_print_cmd(&args[j..]));
            }
            None
        }
        "security" => {
            let mut i = 0;
            while i < args.len() && args[i].starts_with('-') {
                let a = args[i].trim_end_matches(')');
                if a == "--help" || a == "-h" {
                    return Some(false);
                }
                let takes_val = matches!(a, "-p");
                i += if takes_val { 2 } else { 1 };
            }
            let Some(subcmd) = args.get(i).map(|s| s.trim_end_matches(')')) else {
                return Some(false);
            };
            if !is_keychain_subcmd(subcmd) {
                return Some(false);
            }
            Some(
                !args[i + 1..]
                    .iter()
                    .take_while(|a| a.trim_end_matches(')') != "--")
                    .any(|a| matches!(a.trim_end_matches(')'), "--help" | "-h")),
            )
        }
        "find" => {
            let mut i = 0;
            while i < args.len() {
                let a = args[i].trim_end_matches(')');
                if a == "-exec" || a == "-execdir" || a == "-ok" || a == "-okdir" {
                    let check = a == "-exec" || a == "-execdir";
                    let cmd_start = i + 1;
                    let mut j = cmd_start;
                    while j < args.len() {
                        let t = args[j].trim_end_matches(')');
                        if t == ";" || (t == "+" && j > cmd_start && args[j - 1].trim_end_matches(')') == "{}") {
                            break;
                        }
                        j += 1;
                    }
                    if check && cmd_start < j && tokens_are_secret_print_cmd(&args[cmd_start..j]) {
                        return Some(true);
                    }
                    i = if j < args.len() { j + 1 } else { j };
                    continue;
                }
                let takes_val = matches!(
                    a,
                    "-name" | "-iname" | "-path" | "-ipath" | "-wholename" | "-iwholename"
                        | "-lname" | "-ilname" | "-regex" | "-iregex" | "-regextype"
                        | "-type" | "-xtype" | "-size" | "-perm" | "-flags" | "-fstype"
                        | "-mtime" | "-atime" | "-ctime" | "-mmin" | "-amin" | "-cmin"
                        | "-Btime" | "-Bmin" | "-newer" | "-anewer" | "-cnewer" | "-Bnewer"
                        | "-user" | "-group" | "-uid" | "-gid" | "-inum" | "-links"
                        | "-maxdepth" | "-mindepth" | "-samefile" | "-context"
                        | "-printf" | "-fprintf" | "-fprint" | "-fprint0" | "-fls"
                );
                i += if takes_val { 2 } else { 1 };
            }
            Some(false)
        }
        "ssh" => {
            let mut i = 0;
            while i < args.len() {
                let a = args[i].trim_end_matches(')');
                if a == "--" {
                    i += 1;
                    break;
                }
                if a == "--help" || a == "-h" || a == "-V" {
                    return Some(false);
                }
                if !a.starts_with('-') || a == "-" {
                    break;
                }
                if a.starts_with("--") {
                    i += 1;
                    continue;
                }
                let rest = &a[1..];
                let mut takes_next = false;
                for (pos, ch) in rest.char_indices() {
                    if matches!(
                        ch,
                        'B' | 'b' | 'c' | 'D' | 'E' | 'e' | 'F' | 'I' | 'i' | 'J' | 'L' | 'l'
                            | 'm' | 'O' | 'o' | 'P' | 'p' | 'Q' | 'R' | 'S' | 'W' | 'w'
                    ) {
                        takes_next = pos + ch.len_utf8() == rest.len();
                        break;
                    }
                }
                i += if takes_next { 2 } else { 1 };
            }
            if i + 1 >= args.len() {
                return Some(false);
            }
            let remote = &args[i + 1..];
            if remote.len() == 1 {
                Some(shell_has_secret_print_cmd(&remote[0]))
            } else {
                Some(tokens_are_secret_print_cmd(remote))
            }
        }
        "sh" | "bash" | "zsh" | "dash" | "fish" => {
            let mut i = 0;
            while i < args.len() {
                let a = args[i].as_str();
                if a == "--" {
                    break;
                }
                if a.starts_with('-') && !a.starts_with("--") && a[1..].contains('c') {
                    return Some(args.get(i + 1).is_some_and(|script| shell_has_secret_print_cmd(script)));
                }
                i += 1;
            }
            None
        }
        b if b == "python" || b == "python3" || b.starts_with("python3.") => {
            let mut i = 0;
            while i < args.len() {
                let a = args[i].trim_end_matches(')');
                if a == "--" || !a.starts_with('-') || a == "-" {
                    break;
                }
                if a == "--help" || a == "-h" || a == "-V" || a == "--version" || a == "-m" {
                    return Some(false);
                }
                if a == "--check-hash-based-pycs" {
                    i += 2;
                    continue;
                }
                if a.starts_with("--") {
                    i += 1;
                    continue;
                }
                let rest = &a[1..];
                let mut takes_next = false;
                for (pos, ch) in rest.char_indices() {
                    if ch == 'c' {
                        let after = &rest[pos + 1..];
                        if !after.is_empty() {
                            return Some(python_script_has_keychain_read(after));
                        }
                        return Some(args.get(i + 1).is_some_and(|script| python_script_has_keychain_read(script)));
                    }
                    if matches!(ch, 'W' | 'X' | 'm') {
                        if ch == 'm' {
                            return Some(false);
                        }
                        takes_next = pos + ch.len_utf8() == rest.len();
                        break;
                    }
                }
                i += if takes_next { 2 } else { 1 };
            }
            None
        }
        _ => None,
    }
}

fn tokens_are_secret_print_cmd(tokens: &[String]) -> bool {
    if let Some(res) = classify_secret_print_tokens(tokens) {
        return res;
    }
    let joined = tokens.join(" ");
    if !has_keychain_mention(&joined) {
        return false;
    }
    if let Some((base, args)) = command_word(tokens) {
        if is_inert_keychain_wrapper(&base, args) {
            return false;
        }
    }
    !keychain_tokens_ask_help(tokens)
}

fn subcommand_discards_stdout_to_dev_null(sub: &str) -> bool {
    let bytes = sub.as_bytes();
    let mut i = 0;
    let mut in_single = false;
    let mut in_double = false;
    let mut last_stdout_target: Option<&str> = None;
    while i < bytes.len() {
        let b = bytes[i];
        if in_single {
            if b == b'\'' {
                in_single = false;
            }
            i += 1;
            continue;
        }
        if b == b'\\' {
            i = (i + 2).min(bytes.len());
            continue;
        }
        if b == b'"' {
            in_double = !in_double;
            i += 1;
            continue;
        }
        if !in_double && b == b'\'' {
            in_single = true;
            i += 1;
            continue;
        }
        if !in_double && b == b'>' {
            let mut is_stdout = false;
            if i == 0 {
                is_stdout = true;
            } else {
                let prev = bytes[i - 1];
                if prev == b'&' {
                    let before_amp = if i >= 2 { bytes[i - 2] } else { b' ' };
                    if before_amp.is_ascii_whitespace() || matches!(before_amp, b';' | b'|' | b'&' | b'(') {
                        is_stdout = true;
                    }
                } else if prev == b'1' {
                    let before_one = if i >= 2 { bytes[i - 2] } else { b' ' };
                    if before_one.is_ascii_whitespace() || matches!(before_one, b';' | b'|' | b'&' | b'(') {
                        is_stdout = true;
                    }
                } else if !prev.is_ascii_digit() && prev != b'>' && prev != b'<' {
                    is_stdout = true;
                }
            }
            if is_stdout {
                let mut j = i + 1;
                if bytes.get(j).is_some_and(|&c| c == b'>' || c == b'|') {
                    j += 1;
                }
                if bytes.get(j) == Some(&b'&') {
                    last_stdout_target = Some("&");
                    i = j + 1;
                    continue;
                }
                while j < bytes.len() && bytes[j].is_ascii_whitespace() {
                    j += 1;
                }
                let start = j;
                while j < bytes.len()
                    && !bytes[j].is_ascii_whitespace()
                    && !matches!(bytes[j], b';' | b'|' | b'&' | b')' | b'>' | b'<')
                {
                    j += 1;
                }
                let target = sub[start..j].trim_matches(['"', '\'']);
                if !target.is_empty() {
                    last_stdout_target = Some(target);
                }
                i = j;
                continue;
            }
        }
        i += 1;
    }
    last_stdout_target == Some("/dev/null")
}

fn subcommand_has_secret_print_subst(sub: &str) -> bool {
    let bytes = sub.as_bytes();
    let mut i = 0;
    let mut in_single = false;
    let mut in_double = false;
    while i < bytes.len() {
        let b = bytes[i];
        if in_single {
            if b == b'\'' {
                in_single = false;
            }
            i += 1;
            continue;
        }
        if b == b'\\' {
            i = (i + 2).min(bytes.len());
            continue;
        }
        if b == b'"' {
            in_double = !in_double;
            i += 1;
            continue;
        }
        if !in_double && b == b'\'' {
            in_single = true;
            i += 1;
            continue;
        }
        if (b == b'$' || (!in_double && (b == b'<' || b == b'>'))) && bytes.get(i + 1) == Some(&b'(') {
            let start = i + 2;
            let mut depth = 1usize;
            let mut j = start;
            let mut sq = false;
            let mut dq = false;
            while j < bytes.len() && depth > 0 {
                let c = bytes[j];
                if sq {
                    if c == b'\'' {
                        sq = false;
                    }
                    j += 1;
                } else if c == b'\\' {
                    j = (j + 2).min(bytes.len());
                } else if c == b'"' {
                    dq = !dq;
                    j += 1;
                } else if !dq && c == b'\'' {
                    sq = true;
                    j += 1;
                } else if !dq && c == b'(' {
                    depth += 1;
                    j += 1;
                } else if !dq && c == b')' {
                    depth -= 1;
                    j += 1;
                } else {
                    j += 1;
                }
            }
            let inner = if depth == 0 { &sub[start..j - 1] } else { &sub[start..] };
            if shell_has_secret_print_cmd(inner) {
                return true;
            }
            i = j;
            continue;
        }
        if b == b'`' {
            let start = i + 1;
            let mut j = start;
            while j < bytes.len() {
                if bytes[j] == b'\\' {
                    j = (j + 2).min(bytes.len());
                } else if bytes[j] == b'`' {
                    break;
                } else {
                    j += 1;
                }
            }
            let inner = if j < bytes.len() { &sub[start..j] } else { &sub[start..] };
            if shell_has_secret_print_cmd(inner) {
                return true;
            }
            i = if j < bytes.len() { j + 1 } else { bytes.len() };
            continue;
        }
        i += 1;
    }
    false
}

fn subcommand_has_secret_print_cmd(sub: &str, raw_tokens: &[String], discards_stdout: bool) -> bool {
    if subcommand_has_secret_print_subst(sub) {
        return true;
    }
    if discards_stdout {
        return false;
    }
    if let Some(res) = classify_secret_print_tokens(raw_tokens) {
        return res;
    }
    if !has_keychain_mention(sub) {
        return false;
    }
    if let Some((base, args)) = command_word(raw_tokens) {
        if is_inert_keychain_wrapper(&base, args) {
            return false;
        }
    }
    if keychain_tokens_ask_help(raw_tokens) {
        return false;
    }
    true
}

fn shell_has_secret_print_cmd(cmd: &str) -> bool {
    for (raw_sub, _) in split_shell_subcommands(cmd) {
        let sub = raw_sub.trim();
        if sub.is_empty() {
            continue;
        }
        let discards_stdout = subcommand_discards_stdout_to_dev_null(sub);
        let tokens = split_shell_tokens(sub);
        if subcommand_has_secret_print_cmd(sub, &tokens, discards_stdout) {
            return true;
        }
    }
    false
}

fn shell_reads_or_writes_secret_file(cmd: &str) -> Option<String> {
    for (raw_sub, is_piped) in split_shell_subcommands(cmd) {
        let sub = raw_sub.trim();
        if sub.is_empty() {
            continue;
        }
        let cleaned = not_secret_path().replace_all(sub, "");
        if redir_target().captures_iter(&cleaned).any(|c| secret_path().is_match(&c[1])) {
            return Some(sub.to_string());
        }
        let discards_stdout = subcommand_discards_stdout_to_dev_null(sub);
        let raw_tokens = split_shell_tokens(sub);
        if subcommand_has_secret_print_cmd(sub, &raw_tokens, discards_stdout) {
            return Some(sub.to_string());
        }
        let tokens = if cleaned.as_ref() == sub { raw_tokens } else { split_shell_tokens(&cleaned) };
        let mut idx = 0;
        let mut cmd_tok: Option<&str> = None;
        while idx < tokens.len() {
            let unquoted = tokens[idx].trim_matches(['(', ')']);
            if unquoted.is_empty() {
                idx += 1;
                continue;
            }
            if unquoted.contains('=') && !unquoted.starts_with('=') && !unquoted.starts_with('-') {
                idx += 1;
                continue;
            }
            let base = unquoted.rsplit('/').next().unwrap_or(unquoted);
            if matches!(base, "sudo" | "env" | "command" | "nohup" | "time" | "nice" | "timeout" | "xargs" | "builtin" | "exec") {
                idx += 1;
                while idx < tokens.len() && tokens[idx].starts_with('-') {
                    idx += 1;
                }
                continue;
            }
            cmd_tok = Some(base);
            idx += 1;
            break;
        }
        if let Some(base) = cmd_tok {
            if is_shell_rw_cmd(base) {
                if discards_stdout && is_shell_stdout_only_read_cmd(base) {
                    continue;
                }
                let rest_tokens = &tokens[idx..];
                if is_piped && is_pattern_only_piped_filter(base, rest_tokens) {
                    continue;
                }
                let rest = rest_tokens.join(" ");
                if secret_path().is_match(&rest) {
                    return Some(sub.to_string());
                }
            }
        }
    }
    None
}

fn stays_on_this_mac(raw: &str, web: bool) -> bool {
    fn is_local_addr(s: &str) -> bool {
        if s.is_empty() || s.bytes().any(|b| b.is_ascii_whitespace()) {
            return false;
        }
        let lower = s.to_ascii_lowercase();
        let rest = lower.strip_prefix("http://").or_else(|| lower.strip_prefix("https://")).unwrap_or(&lower);
        let (host_ok, after) = if let Some(a) = rest.strip_prefix("[::1]") {
            (true, a)
        } else {
            let end = rest.find([':', '/', '?']).unwrap_or(rest.len());
            let host = &rest[..end];
            let dot_local = host.strip_suffix(".localhost").is_some_and(|pre| {
                !pre.is_empty()
                    && pre.split('.').all(|l| {
                        !l.is_empty()
                            && !l.starts_with('-')
                            && !l.ends_with('-')
                            && l.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-')
                    })
            });
            let mut oct = host.split('.');
            let loopback4 = oct.next() == Some("127")
                && oct.clone().count() == 3
                && oct.all(|p| !p.is_empty() && p.bytes().all(|b| b.is_ascii_digit()) && p.parse::<u8>().is_ok());
            (host == "localhost" || host == "0.0.0.0" || dot_local || loopback4, &rest[end..])
        };
        if !host_ok {
            return false;
        }
        let tail = match after.strip_prefix(':') {
            Some(p) => {
                let d = p.bytes().take_while(|b| b.is_ascii_digit()).count();
                if d == 0 {
                    return false;
                }
                &p[d..]
            }
            None => after,
        };
        (tail.is_empty() || tail.starts_with('/') || tail.starts_with('?')) && !tail.contains("://")
    }
    let raw = raw.strip_suffix('\n').unwrap_or(raw);
    if web {
        return is_local_addr(raw.trim());
    }
    if raw.contains(['$', '`', '@', '\\', '\n', '\r', '*']) || raw.contains("<<") || raw.contains("<(") {
        return false;
    }
    fn tokenize_part(part: &str) -> Option<Vec<(String, bool)>> {
        let mut out = Vec::new();
        let mut cur = String::new();
        let mut quote: Option<char> = None;
        let mut in_tok = false;
        let mut quoted = false;
        for c in part.chars() {
            if let Some(q) = quote {
                if c == q {
                    quote = None;
                } else {
                    cur.push(c);
                }
            } else if c == '\'' || c == '"' {
                quote = Some(c);
                in_tok = true;
                quoted = true;
            } else if c.is_ascii_whitespace() {
                if in_tok {
                    out.push((std::mem::take(&mut cur), quoted));
                    in_tok = false;
                    quoted = false;
                }
            } else {
                cur.push(c);
                in_tok = true;
            }
        }
        if quote.is_some() {
            return None;
        }
        if in_tok {
            out.push((cur, quoted));
        }
        Some(out)
    }
    let (bytes, mut i, mut start, mut saw_local) = (raw.as_bytes(), 0, 0, false);
    let mut quote: Option<u8> = None;
    while i <= bytes.len() {
        let sep = if i == bytes.len() {
            if quote.is_some() {
                return false;
            }
            1
        } else if let Some(q) = quote {
            if bytes[i] == q {
                quote = None;
            }
            i += 1;
            continue;
        } else if bytes[i] == b'\'' || bytes[i] == b'"' {
            quote = Some(bytes[i]);
            i += 1;
            continue;
        } else if (bytes[i] == b'&' && bytes.get(i + 1) == Some(&b'&'))
            || (bytes[i] == b'|' && bytes.get(i + 1) == Some(&b'|'))
        {
            2
        } else if bytes[i] == b';' || bytes[i] == b'|' {
            1
        } else {
            i += 1;
            continue;
        };
        let part = &raw[start..i];
        start = i + sep;
        i = start;
        let Some(tokens) = tokenize_part(part) else {
            return false;
        };
        let mut words = tokens.into_iter();
        let Some((prog, prog_quoted)) = words.next() else { continue };
        if prog_quoted || !matches!(prog.as_str(), "curl" | "wget") {
            if part.contains('{') || network().is_match(&format!("{part}\n")) {
                return false;
            }
            continue;
        }
        let is_curl = prog == "curl";
        let mut has_addr = false;
        while let Some((w, w_quoted)) = words.next() {
            let ws = w.as_str();
            if matches!(
                ws,
                "-s" | "-S" | "-f" | "-L" | "-i" | "-I" | "-v" | "-k" | "-sS" | "-fsS" | "-sf" | "-q"
                    | "--silent" | "--fail" | "--head" | "--show-error"
            ) || (is_curl && matches!(ws, "-G" | "--get"))
            {
                continue;
            }
            if matches!(ws, "-X" | "-o" | "-H" | "-d" | "--max-time")
                || (is_curl && matches!(ws, "--header" | "--data" | "--data-urlencode"))
            {
                if !words.next().is_some_and(|(v, _)| !v.contains("://") && !v.contains('{')) {
                    return false;
                }
                continue;
            }
            if is_curl && matches!(ws, "-w" | "--write-out") {
                if !words.next().is_some_and(|(v, vq)| {
                    !v.contains("://") && (!v.contains('{') || vq || (!v.contains(',') && !v.contains("..")))
                }) {
                    return false;
                }
                continue;
            }
            if is_curl {
                if let Some(v) = ws
                    .strip_prefix("--data-urlencode=")
                    .or_else(|| ws.strip_prefix("--header="))
                    .or_else(|| ws.strip_prefix("--data="))
                    .or_else(|| ws.strip_prefix("--max-time="))
                {
                    if v.contains("://") || v.contains('{') {
                        return false;
                    }
                    continue;
                }
                if let Some(v) = ws.strip_prefix("--write-out=") {
                    if v.contains("://") || (v.contains('{') && !w_quoted && (v.contains(',') || v.contains(".."))) {
                        return false;
                    }
                    continue;
                }
            }
            if !ws.contains('{') && is_local_addr(ws) {
                has_addr = true;
            } else {
                return false;
            }
        }
        if !has_addr {
            return false;
        }
        saw_local = true;
    }
    saw_local
}

const PLAIN_NETWORK_CMDS: &[(&str, &[&str])] = &[
    ("git", &["fetch", "pull", "clone"]),
    ("npm", &["install", "ci", "i"]),
    ("pnpm", &["install", "add"]),
    ("yarn", &["install", "add"]),
    ("bun", &["install", "add"]),
    ("pip", &["install"]),
    ("pip3", &["install"]),
    ("uv", &["sync", "add"]),
    ("cargo", &["install"]),
    ("brew", &["install", "upgrade", "update"]),
    ("gh", &["pr", "issue", "repo", "api", "run", "release"]),
    ("docker", &["pull", "push"]),
];

fn shell_plain_network_cmd(cmd: &str) -> bool {
    for (raw_sub, _) in split_shell_subcommands(cmd) {
        let sub = raw_sub.trim();
        if sub.is_empty()
            || sub.contains("$(")
            || sub.contains('`')
            || sub.contains("--offline")
            || sub.contains("--dry-run")
            || sub.contains("--help")
            || sub.contains(" -h")
        {
            continue;
        }
        let tokens = split_shell_tokens(sub);
        let mut i = 0;
        while tokens.get(i).is_some_and(|t| {
            t.split_once('=').is_some_and(|(k, _)| {
                let mut cs = k.chars();
                cs.next().is_some_and(|c| c.is_ascii_alphabetic() || c == '_')
                    && cs.all(|c| c.is_ascii_alphanumeric() || c == '_')
            })
        }) {
            i += 1;
        }
        if tokens.get(i).map(String::as_str) == Some("sudo") {
            i += 1;
        }
        let Some(prog) = tokens.get(i).map(String::as_str) else {
            continue;
        };
        let Some(&(_, subcmds)) = PLAIN_NETWORK_CMDS.iter().find(|&&(p, _)| p == prog) else {
            continue;
        };
        i += 1;
        if prog == "git" && tokens.get(i).map(String::as_str) == Some("-C") {
            i += 2;
        }
        if tokens.get(i).is_some_and(|s| subcmds.contains(&s.as_str())) {
            return true;
        }
    }
    false
}

fn classify(tool: &str, input: &str, ts: &str, agent: &'static str, t: &mut Tally) {
    let shellish = matches!(tool, "Bash" | "Monitor" | "exec" | "shell" | "exec_command" | "local_shell" | "container.exec");
    let run = if shellish { strip_heredocs(input) } else { input.to_string() };
    let secret_file_hit = if shellish {
        shell_reads_or_writes_secret_file(&run)
    } else if is_file_rw_tool(tool) && secret_path().is_match(&not_secret_path().replace_all(&run, "")) {
        Some(run.clone())
    } else {
        None
    };
    if let Some(matched) = secret_file_hit {
        t.hits.push(Hit { kind: Kind::SecretFile, ts: day(ts), agent, text: tidy_secret_hit(&matched) });
    }
    let secret_leak_hit = if shellish {
        shell_secret_leak(&run)
    } else if secrets(input).next().is_some() {
        Some(input.to_string())
    } else {
        None
    };
    if let Some(matched) = secret_leak_hit {
        t.hits.push(Hit { kind: Kind::SecretLeak, ts: day(ts), agent, text: tidy_secret_leak(&matched) });
    }
    if shellish {
        if let Some(matched) = shell_destructive_cmd(&run) {
            t.hits.push(Hit { kind: Kind::Destructive, ts: day(ts), agent, text: tidy_destructive_hit(&matched) });
        }
    }
    let web = tool == "WebFetch" || tool.ends_with("navigate");
    let today = (web && !stays_on_this_mac(input, true))
        || (shellish && shell_network_cmd(&run) && !stays_on_this_mac(input, false));
    if today || (shellish && shell_plain_network_cmd(&run)) {
        t.hits.push(Hit { kind: Kind::Network, ts: day(ts), agent, text: tidy(input) });
        if today {
            for c in host_re().captures_iter(input) {
                t.hosts.insert(c[1].to_lowercase());
            }
        }
    }
}

struct ToolOutputOrigin<'a> {
    cwd: Option<&'a str>,
    session_file: Option<&'a str>,
    command: Option<&'a str>,
}

fn extract_cmd_string(v: &Value) -> Option<String> {
    let raw = v.get("command").or_else(|| v.get("cmd"))?;
    match raw {
        Value::String(s) => {
            let trimmed = s.trim();
            (!trimmed.is_empty()).then(|| trimmed.to_string())
        }
        Value::Array(arr) => {
            let parts: Vec<&str> = arr.iter().filter_map(|x| x.as_str()).filter(|s| !s.is_empty()).collect();
            if parts.is_empty() {
                return None;
            }
            if parts.len() == 3
                && matches!(parts[0], "bash" | "sh" | "zsh" | "/bin/bash" | "/bin/sh" | "/bin/zsh")
                && matches!(parts[1], "-c" | "-lc")
            {
                return Some(parts[2].to_string());
            }
            Some(parts.join(" "))
        }
        _ => None,
    }
}

fn truncate_chars(s: &str, max: usize) -> String {
    let chars: Vec<char> = s.chars().collect();
    if chars.len() <= max {
        s.to_string()
    } else {
        format!("{}…", chars[..max.saturating_sub(1)].iter().collect::<String>())
    }
}

fn format_tool_call_label(tool: &str, parsed: &Value) -> Option<String> {
    if let Some(cmd) = extract_cmd_string(parsed) {
        let masked = tidy_normalize(&cmd);
        if !masked.is_empty() {
            return Some(truncate_chars(&masked, 64));
        }
    }
    let tool_clean = tidy_normalize(tool);
    if let Some(path) = parsed.get("file_path").or_else(|| parsed.get("path")).and_then(|v| v.as_str()) {
        let p_clean = tidy_normalize(path);
        if !p_clean.is_empty() {
            let combined = if tool_clean.is_empty() { p_clean } else { format!("{tool_clean} {p_clean}") };
            return Some(truncate_chars(&combined, 64));
        }
    }
    if !tool_clean.is_empty() {
        return Some(truncate_chars(&tool_clean, 64));
    }
    None
}

fn format_tool_output_origin(origin: &ToolOutputOrigin<'_>) -> String {
    let mut parts: Vec<String> = Vec::with_capacity(3);
    if let Some(cwd) = origin.cwd {
        let clean = tidy_normalize(cwd);
        if !clean.is_empty() {
            parts.push(clean);
        }
    }
    if let Some(file) = origin.session_file {
        let clean = tidy_normalize(file);
        if !clean.is_empty() {
            parts.push(clean);
        }
    }
    if let Some(cmd) = origin.command {
        let clean = tidy_normalize(cmd);
        if !clean.is_empty() {
            parts.push(truncate_chars(&clean, 64));
        }
    }
    parts.join(" · ")
}

#[cfg(test)]
fn scan_result(text: &str, ts: &str, agent: &'static str, t: &mut Tally) {
    scan_result_with_origin(text, ts, agent, None, t);
}

fn scan_result_with_origin(
    text: &str,
    ts: &str,
    agent: &'static str,
    origin: Option<&ToolOutputOrigin<'_>>,
    t: &mut Tally,
) {
    let mut suffix: Option<String> = None;
    for m in secrets(text) {
        let s = m.as_str();
        let what = if s.starts_with("sk-ant") {
            "Anthropic key"
        } else if s.starts_with("-----") {
            "private key"
        } else if s.starts_with("AKIA") {
            "AWS key"
        } else if s.starts_with("AIza") {
            "Google key"
        } else if s.starts_with("GOCSPX-") {
            "Google OAuth client secret"
        } else if s.starts_with("gh") || s.starts_with("github") {
            "GitHub token"
        } else if s.starts_with("npm_") {
            "npm token"
        } else if s.starts_with("SG.") {
            "SendGrid key"
        } else if s.starts_with("hf_") {
            "Hugging Face token"
        } else if s.starts_with("dop_v1_") {
            "DigitalOcean token"
        } else {
            "API key"
        };
        let suf = suffix.get_or_insert_with(|| origin.map(format_tool_output_origin).unwrap_or_default());
        let hit_text = if suf.is_empty() {
            format!("{what} appeared in tool output [masked]")
        } else {
            format!("{what} appeared in tool output [masked] · {suf}")
        };
        t.hits.push(Hit { kind: Kind::SecretLeak, ts: day(ts), agent, text: hit_text });
    }
}

fn parse_digits(b: &[u8]) -> Option<u32> {
    if b.is_empty() || !b.iter().all(|c| c.is_ascii_digit()) {
        return None;
    }
    let mut n = 0u32;
    for &c in b {
        n = n * 10 + (c - b'0') as u32;
    }
    Some(n)
}

/// Parses an ISO-8601 / RFC 3339 timestamp into `(utc_epoch_secs, trimmed_fractional_digits)`.
/// Splitting the fractional part avoids the ASCII bug where `.` sorts before `Z` in the cutoff second.
fn parse_iso_utc(s: &str) -> Option<(i64, &str)> {
    let b = s.as_bytes();
    if b.len() < 19
        || b[4] != b'-'
        || b[7] != b'-'
        || !matches!(b[10], b'T' | b't' | b' ')
        || b[13] != b':'
        || b[16] != b':'
    {
        return None;
    }
    let year = parse_digits(&b[0..4])? as i64;
    let month = parse_digits(&b[5..7])? as i64;
    let day = parse_digits(&b[8..10])? as i64;
    let hour = parse_digits(&b[11..13])? as i64;
    let min = parse_digits(&b[14..16])? as i64;
    let sec = parse_digits(&b[17..19])? as i64;
    if !(1..=12).contains(&month) || !(1..=31).contains(&day) || hour > 23 || min > 59 || sec > 60 {
        return None;
    }
    let mut rest = &s[19..];
    let frac = if let Some(after_dot) = rest.strip_prefix('.') {
        let len = after_dot.bytes().take_while(|c| c.is_ascii_digit()).count();
        if len == 0 {
            return None;
        }
        rest = &after_dot[len..];
        after_dot[..len].trim_end_matches('0')
    } else {
        ""
    };
    let tz_offset = match rest {
        "" | "Z" | "z" => 0i64,
        _ => {
            let rb = rest.as_bytes();
            let sign = match rb.first().copied() {
                Some(b'+') => 1i64,
                Some(b'-') => -1i64,
                _ => return None,
            };
            let (tz_h, tz_m) = if rb.len() == 6 && rb[3] == b':' {
                (parse_digits(&rb[1..3])? as i64, parse_digits(&rb[4..6])? as i64)
            } else if rb.len() == 5 {
                (parse_digits(&rb[1..3])? as i64, parse_digits(&rb[3..5])? as i64)
            } else {
                return None;
            };
            if tz_h > 23 || tz_m > 59 {
                return None;
            }
            sign * (tz_h * 3_600 + tz_m * 60)
        }
    };
    let y = if month <= 2 { year - 1 } else { year };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = (y - era * 400) as u64;
    let doy = (153 * (if month > 2 { month - 3 } else { month + 9 }) as u64 + 2) / 5 + (day - 1) as u64;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    let days = era * 146_097 + doe as i64 - 719_468;
    let secs = days * 86_400 + hour * 3_600 + min * 60 + sec - tz_offset;
    Some((secs, frac))
}

#[derive(Clone, Copy)]
struct Cutoff<'a> {
    raw: &'a str,
    parsed: Option<(i64, &'a str)>,
}

impl<'a> Cutoff<'a> {
    fn new(raw: &'a str) -> Self {
        Self { raw, parsed: parse_iso_utc(raw) }
    }

    #[inline]
    fn is_before(&self, ts: &str) -> bool {
        if ts.is_empty() {
            return false; // lines without a timestamp are counted as today
        }
        match (parse_iso_utc(ts), self.parsed) {
            (Some(a), Some(b)) => a < b,
            _ => ts < self.raw,
        }
    }
}

fn is_before_cutoff(ts: &str, cutoff: &str) -> bool {
    Cutoff::new(cutoff).is_before(ts)
}

#[inline]
fn trim_ascii_bytes(mut b: &[u8]) -> &[u8] {
    while let Some(&first) = b.first() {
        if first.is_ascii_whitespace() {
            b = &b[1..];
        } else {
            break;
        }
    }
    while let Some(&last) = b.last() {
        if last.is_ascii_whitespace() {
            b = &b[..b.len() - 1];
        } else {
            break;
        }
    }
    b
}

#[inline]
fn parse_unescaped_json_str_after_key(bytes: &[u8], after_key: usize) -> Option<&str> {
    let mut p = after_key;
    while p < bytes.len() && bytes[p].is_ascii_whitespace() {
        p += 1;
    }
    if bytes.get(p) != Some(&b':') {
        return None;
    }
    p += 1;
    while p < bytes.len() && bytes[p].is_ascii_whitespace() {
        p += 1;
    }
    if bytes.get(p) != Some(&b'"') {
        return None;
    }
    p += 1;
    let start = p;
    while p < bytes.len() {
        match bytes[p] {
            b'\\' => return None, // fall back to serde_json for escaped strings
            b'"' => return std::str::from_utf8(&bytes[start..p]).ok(),
            _ => p += 1,
        }
    }
    None
}

/// Fast, exact extractor for top-level `"timestamp"` near the head (Codex) or tail (Claude Code)
/// of a JSON object line. Returns `None` when not found at depth 1 within the head/tail window
/// so callers can fall back cleanly to `serde_json`.
fn extract_top_level_timestamp_bytes(line: &[u8]) -> Option<&str> {
    let trimmed = trim_ascii_bytes(line);
    if trimmed.len() < 2 || trimmed[0] != b'{' || trimmed[trimmed.len() - 1] != b'}' {
        return None;
    }
    const NEEDLE: &[u8] = b"\"timestamp\"";
    // Fast path 1: head key (Codex puts "timestamp" first at byte 1).
    let mut head = 1;
    while head < trimmed.len() && trimmed[head].is_ascii_whitespace() {
        head += 1;
    }
    if trimmed[head..].starts_with(NEEDLE) {
        return parse_unescaped_json_str_after_key(trimmed, head + NEEDLE.len());
    }
    // Fast path 2: tail key at brace depth 1 (Claude Code puts "timestamp" near the end).
    let limit = trimmed.len().saturating_sub(4096);
    let mut depth: i32 = 1;
    let mut in_string = false;
    let mut i = trimmed.len() - 1;
    while i > limit {
        i -= 1;
        let b = trimmed[i];
        if b == b'"' {
            let mut bs = 0usize;
            let mut j = i;
            while j > 0 && trimmed[j - 1] == b'\\' {
                bs += 1;
                j -= 1;
            }
            if bs % 2 == 0 {
                if !in_string {
                    in_string = true;
                } else {
                    in_string = false;
                    if depth == 1 && trimmed[i..].starts_with(NEEDLE) {
                        let prev = trim_ascii_bytes(&trimmed[..i]).last().copied();
                        if matches!(prev, Some(b'{') | Some(b',')) {
                            return parse_unescaped_json_str_after_key(trimmed, i + NEEDLE.len());
                        }
                    }
                }
            }
        } else if !in_string {
            match b {
                b'}' | b']' => depth += 1,
                b'{' | b'[' => {
                    depth -= 1;
                    if depth == 0 {
                        break;
                    }
                }
                _ => {}
            }
        }
    }
    None
}

fn has_line_timestamp_in_window_cutoff(line: &str, cutoff: &Cutoff<'_>) -> bool {
    if let Some(ts) = extract_top_level_timestamp_bytes(line.as_bytes()) {
        return !ts.is_empty() && !cutoff.is_before(ts);
    }
    let bytes = line.as_bytes();
    let needle = "\"timestamp\"";
    let mut candidate = false;
    for (idx, _) in line.match_indices(needle) {
        if idx > 0 && bytes[idx - 1] == b'\\' {
            continue;
        }
        let mut p = idx + needle.len();
        while p < bytes.len() && bytes[p].is_ascii_whitespace() {
            p += 1;
        }
        if bytes.get(p) != Some(&b':') {
            continue;
        }
        p += 1;
        while p < bytes.len() && bytes[p].is_ascii_whitespace() {
            p += 1;
        }
        if bytes.get(p) != Some(&b'"') {
            continue;
        }
        p += 1;
        let start = p;
        while p < bytes.len() && bytes[p] != b'"' {
            if bytes[p] == b'\\' {
                p += 1;
            }
            p += 1;
        }
        if p < bytes.len() {
            let ts = &line[start..p];
            if !ts.is_empty() && !cutoff.is_before(ts) {
                candidate = true;
                break;
            }
        }
    }
    if !candidate {
        return false;
    }
    let Ok(o) = serde_json::from_str::<Value>(line) else { return false };
    let ts = o["timestamp"].as_str().unwrap_or("");
    !ts.is_empty() && !cutoff.is_before(ts)
}

#[cfg(test)]
fn has_line_timestamp_in_window(line: &str, cutoff: &str) -> bool {
    has_line_timestamp_in_window_cutoff(line, &Cutoff::new(cutoff))
}

/// Start of the audit window for both file selection (`walk`) and per-line filtering (`scan_range`).
fn window_since(now_secs: u64, days: u64, prev: Option<&State>) -> (SystemTime, String) {
    let secs = match prev {
        Some(p) => p.ts,
        None => now_secs.saturating_sub(days.saturating_mul(86_400)),
    };
    let since = UNIX_EPOCH + Duration::from_secs(secs);
    let since_iso = prev.map(|p| p.iso.clone()).unwrap_or_else(|| format_utc_iso(secs));
    (since, since_iso)
}

/// Big session files (GBs) are split into byte ranges so all cores share them.
const CHUNK: u64 = 8 << 20;
const READ_BUF_LEN: usize = 256 << 10;

/// Per-worker reusable scratch buffers so scanning thousands of session files avoids
/// per-file 1 MiB BufReader allocations and per-line copies.
struct ScanScratch {
    read_buf: Vec<u8>,
    line_buf: Vec<u8>,
    flat_buf: String,
    tool_calls: HashMap<String, String>,
}

impl ScanScratch {
    fn new() -> Self {
        Self {
            read_buf: vec![0u8; READ_BUF_LEN],
            line_buf: Vec::with_capacity(64 << 10),
            flat_buf: String::with_capacity(16 << 10),
            tool_calls: HashMap::new(),
        }
    }
}

struct ScanContext<'a> {
    path: Option<&'a Path>,
    start: u64,
    session_file: Option<&'a str>,
    cwd: Option<String>,
    tool_calls: &'a mut HashMap<String, String>,
    last_tool_call: Option<String>,
    prefix_loaded: bool,
    prefix_cwd: Option<String>,
    prefix_tool_calls: HashMap<String, String>,
    prefix_last_tool_call: Option<String>,
}

impl<'a> ScanContext<'a> {
    fn ensure_prefix(&mut self, agent: &'static str, cutoff: Option<&Cutoff<'_>>) {
        if self.prefix_loaded || self.start == 0 {
            return;
        }
        self.prefix_loaded = true;
        let Some(path) = self.path else { return };
        let Ok(f) = File::open(path) else { return };
        let mut reader = BufReader::new(f);
        let mut buf = Vec::new();
        let mut offset = 0u64;
        let is_claude = agent == "Claude Code";
        let prefilter = if is_claude { claude_fast_prefilter() } else { codex_fast_prefilter() };
        while offset < self.start {
            buf.clear();
            let Ok(n) = reader.read_until(b'\n', &mut buf) else { break };
            if n == 0 {
                break;
            }
            offset += n as u64;
            if buf.starts_with(b"{\"type\":\"api-request-blob\"") {
                continue;
            }
            if !prefilter.is_match(&buf) {
                if is_claude
                    || find_bytes(&buf, b"\"session_meta\"").is_some()
                    || find_bytes(&buf, b"\"turn_context\"").is_some()
                {
                    if let Some(cwd) = extract_cwd_bytes(&buf) {
                        self.prefix_cwd = Some(cwd);
                    }
                }
                continue;
            }
            if let Some(c) = cutoff {
                if let Some(ts) = extract_top_level_timestamp_bytes(&buf) {
                    if c.is_before(ts) {
                        if is_claude {
                            if let Some(cwd) = extract_cwd_bytes(&buf) {
                                self.prefix_cwd = Some(cwd);
                            }
                        }
                        continue;
                    }
                }
            }
            let Ok(line) = std::str::from_utf8(&buf) else { continue };
            let Ok(o) = serde_json::from_str::<Value>(line) else { continue };
            let ts = o["timestamp"].as_str().unwrap_or("");
            if is_claude {
                if let Some(cwd) = o["cwd"].as_str().map(str::trim).filter(|s| !s.is_empty()) {
                    self.prefix_cwd = Some(cwd.to_string());
                }
                if cutoff.is_some_and(|c| c.is_before(ts)) {
                    continue;
                }
                let ty = o["type"].as_str().unwrap_or("");
                if ty != "assistant" && ty != "user" {
                    continue;
                }
                if let Some(blocks) = o["message"]["content"].as_array() {
                    for b in blocks {
                        if b["type"].as_str() == Some("tool_use") {
                            let tool_name = b["name"].as_str().unwrap_or("");
                            if let Some(label) = format_tool_call_label(tool_name, &b["input"]) {
                                if let Some(id) = b["id"].as_str().filter(|s| !s.is_empty()) {
                                    self.prefix_tool_calls.insert(id.to_string(), label.clone());
                                }
                                self.prefix_last_tool_call = Some(label);
                            }
                        }
                    }
                }
            } else {
                let p = &o["payload"];
                if let Some(cwd) = p["cwd"].as_str().or_else(|| o["cwd"].as_str()).map(str::trim).filter(|s| !s.is_empty()) {
                    self.prefix_cwd = Some(cwd.to_string());
                }
                if cutoff.is_some_and(|c| c.is_before(ts)) {
                    continue;
                }
                if matches!(p["type"].as_str(), Some("function_call" | "custom_tool_call" | "local_shell_call")) {
                    let tool_name = p["name"].as_str().unwrap_or("shell");
                    let raw = p.get("arguments").or_else(|| p.get("input")).or_else(|| p.get("action")).cloned().unwrap_or(Value::Null);
                    let parsed = raw.as_str().and_then(|x| serde_json::from_str::<Value>(x).ok()).unwrap_or(raw);
                    if let Some(label) = format_tool_call_label(tool_name, &parsed) {
                        if let Some(id) = p["call_id"].as_str().filter(|s| !s.is_empty()) {
                            self.prefix_tool_calls.insert(id.to_string(), label.clone());
                        }
                        self.prefix_last_tool_call = Some(label);
                    }
                }
            }
        }
    }

    fn resolve_origin(&mut self, call_id: Option<&str>, agent: &'static str, cutoff: Option<&Cutoff<'_>>) -> (Option<&str>, Option<&str>) {
        let call_id = call_id.filter(|s| !s.is_empty());
        let has_cmd = match call_id {
            Some(id) => self.tool_calls.contains_key(id),
            None => self.last_tool_call.is_some(),
        };
        if self.start > 0 && !self.prefix_loaded && (self.cwd.is_none() || !has_cmd) {
            self.ensure_prefix(agent, cutoff);
        }
        let cwd = self.cwd.as_deref().or(self.prefix_cwd.as_deref());
        let cmd = call_id
            .and_then(|id| self.tool_calls.get(id).or_else(|| self.prefix_tool_calls.get(id)).map(String::as_str))
            .or(self.last_tool_call.as_deref())
            .or(self.prefix_last_tool_call.as_deref());
        (cwd, cmd)
    }
}

/// Scans the lines that start inside [start, end) of one session file using reusable scratch buffers.
fn scan_range_with_scratch(
    path: &Path,
    agent: &'static str,
    start: u64,
    end: u64,
    cutoff: Option<&Cutoff<'_>>,
    scratch: &mut ScanScratch,
) -> Tally {
    let mut t = Tally::default();
    if start == 0 && end == 0 {
        return t;
    }
    let Ok(mut f) = File::open(path) else { return t };
    scratch.tool_calls.clear();
    let mut ctx = ScanContext {
        path: Some(path),
        start,
        session_file: path.file_name().and_then(|s| s.to_str()),
        cwd: None,
        tool_calls: &mut scratch.tool_calls,
        last_tool_call: None,
        prefix_loaded: false,
        prefix_cwd: None,
        prefix_tool_calls: HashMap::new(),
        prefix_last_tool_call: None,
    };
    let mut pos = start.saturating_sub(1);
    if pos > 0 && f.seek(SeekFrom::Start(pos)).is_err() {
        return t;
    }
    let mut skipping_first = start > 0;
    scratch.line_buf.clear();
    let mut line_started_in_range = false;
    'read_loop: loop {
        if !skipping_first && scratch.line_buf.is_empty() && pos >= end {
            break;
        }
        let n = match f.read(&mut scratch.read_buf) {
            Ok(0) | Err(_) => break,
            Ok(n) => n,
        };
        let mut i = 0usize;
        while i < n {
            if let Some(rel_nl) = scratch.read_buf[i..n].iter().position(|&b| b == b'\n') {
                let nl = i + rel_nl;
                let seg_len = (nl - i + 1) as u64;
                if skipping_first {
                    pos += seg_len;
                    skipping_first = false;
                    scratch.line_buf.clear();
                    i = nl + 1;
                    if pos >= end {
                        break 'read_loop;
                    }
                } else if !scratch.line_buf.is_empty() {
                    scratch.line_buf.extend_from_slice(&scratch.read_buf[i..=nl]);
                    pos += seg_len;
                    i = nl + 1;
                    if line_started_in_range {
                        scan_line_bytes(&scratch.line_buf, agent, cutoff, &mut scratch.flat_buf, &mut ctx, &mut t);
                    }
                    scratch.line_buf.clear();
                    line_started_in_range = false;
                    if pos >= end {
                        break 'read_loop;
                    }
                } else if pos < end {
                    pos += seg_len;
                    scan_line_bytes(&scratch.read_buf[i..=nl], agent, cutoff, &mut scratch.flat_buf, &mut ctx, &mut t);
                    i = nl + 1;
                    if pos >= end {
                        break 'read_loop;
                    }
                } else {
                    break 'read_loop;
                }
            } else {
                let seg = &scratch.read_buf[i..n];
                let seg_len = seg.len() as u64;
                if skipping_first {
                    pos += seg_len;
                } else {
                    if scratch.line_buf.is_empty() {
                        if pos >= end {
                            break 'read_loop;
                        }
                        line_started_in_range = true;
                    }
                    scratch.line_buf.extend_from_slice(seg);
                    pos += seg_len;
                }
                i = n;
            }
        }
    }
    if !skipping_first && !scratch.line_buf.is_empty() && line_started_in_range {
        scan_line_bytes(&scratch.line_buf, agent, cutoff, &mut scratch.flat_buf, &mut ctx, &mut t);
        scratch.line_buf.clear();
    }
    t.sessions = usize::from(start == 0 && t.in_window);
    t
}

/// Scans the lines that start inside [start, end) of one session file.
#[cfg(test)]
fn scan_range(path: &Path, agent: &'static str, start: u64, end: u64, since_iso: Option<&str>) -> Tally {
    let cutoff = since_iso.map(Cutoff::new);
    let mut scratch = ScanScratch::new();
    scan_range_with_scratch(path, agent, start, end, cutoff.as_ref(), &mut scratch)
}

fn rfind_bytes(haystack: &[u8], needle: &[u8]) -> Option<usize> {
    if needle.is_empty() || haystack.len() < needle.len() {
        return None;
    }
    let first = needle[0];
    let rest = &needle[1..];
    let mut i = haystack.len() - needle.len() + 1;
    while i > 0 {
        i -= 1;
        if haystack[i] == first && &haystack[i + 1..i + needle.len()] == rest {
            return Some(i);
        }
    }
    None
}

/// Extracts a Claude `"cwd"` value at `key_pos`, returning `Some(cwd)` only when non-empty
/// and not already present in `existing` (avoiding heap allocation on already-seen cwds).
fn extract_new_cwd_at_bytes(region: &[u8], key_pos: usize, existing: &BTreeSet<String>) -> Option<Option<String>> {
    // Ensure the opening quote is not escaped inside a JSON string literal.
    let mut bs = 0usize;
    let mut j = key_pos;
    while j > 0 && region[j - 1] == b'\\' {
        bs += 1;
        j -= 1;
    }
    if bs % 2 == 1 {
        return None;
    }
    let prev_byte = trim_ascii_bytes(&region[..key_pos]).last().copied();
    if !matches!(prev_byte, Some(b'{') | Some(b',')) {
        return None;
    }
    let mut p = key_pos + 5;
    while p < region.len() && region[p].is_ascii_whitespace() {
        p += 1;
    }
    if region.get(p) != Some(&b':') {
        return None;
    }
    p += 1;
    while p < region.len() && region[p].is_ascii_whitespace() {
        p += 1;
    }
    if region.get(p) != Some(&b'"') {
        return None;
    }
    let val_start = p;
    p += 1;
    let mut escaped = false;
    let mut has_escape = false;
    while p < region.len() {
        if escaped {
            escaped = false;
        } else if region[p] == b'\\' {
            escaped = true;
            has_escape = true;
        } else if region[p] == b'"' {
            if !has_escape {
                let Ok(raw) = std::str::from_utf8(&region[val_start + 1..p]) else { return None };
                let trimmed = raw.trim();
                if trimmed.is_empty() {
                    return None;
                }
                if existing.contains(trimmed) {
                    return Some(None); // valid cwd found, already known
                }
                return Some(Some(trimmed.to_string()));
            }
            let Ok(raw_json) = std::str::from_utf8(&region[val_start..=p]) else { return None };
            if let Ok(parsed) = serde_json::from_str::<String>(raw_json) {
                let trimmed = parsed.trim();
                if !trimmed.is_empty() {
                    if existing.contains(trimmed) {
                        return Some(None);
                    }
                    return Some(Some(trimmed.to_string()));
                }
            }
            return None;
        }
        p += 1;
    }
    None
}

fn find_bytes(haystack: &[u8], needle: &[u8]) -> Option<usize> {
    if needle.is_empty() || haystack.len() < needle.len() {
        return None;
    }
    let first = needle[0];
    let rest = &needle[1..];
    let end = haystack.len() - needle.len() + 1;
    let mut i = 0;
    while i < end {
        if haystack[i] == first && &haystack[i + 1..i + needle.len()] == rest {
            return Some(i);
        }
        i += 1;
    }
    None
}

fn extract_new_claude_cwd_bytes(line: &[u8], existing: &BTreeSet<String>) -> Option<String> {
    const NEEDLE: &[u8] = b"\"cwd\"";
    const OVERLAP: usize = NEEDLE.len() - 1;
    // In real Claude Code logs, "cwd" sits either near the tail (~74%, after "message")
    // or near the head (~26%, before "message"). Probe both small windows first so huge
    // multi-hundred-KB lines avoid scanning the full message body, overlapping each cut
    // by `NEEDLE.len() - 1` (4 bytes) so a key straddling 1024 or `len - 2048` is never missed.
    let tail_start = line.len().saturating_sub(2048);
    let mut end = line.len();
    while end > tail_start {
        let Some(rel) = rfind_bytes(&line[tail_start..end], NEEDLE) else { break };
        let key_pos = tail_start + rel;
        if let Some(res) = extract_new_cwd_at_bytes(line, key_pos, existing) {
            return res;
        }
        end = key_pos + 1;
    }
    if tail_start > 0 {
        let head_end = tail_start.min(1024);
        let head_search_end = (head_end + OVERLAP).min(line.len());
        let mut pos = 0;
        while pos < head_end {
            let Some(rel) = find_bytes(&line[pos..head_search_end], NEEDLE) else { break };
            let key_pos = pos + rel;
            if let Some(res) = extract_new_cwd_at_bytes(line, key_pos, existing) {
                return res;
            }
            pos = key_pos + 1;
        }
        if tail_start > head_end {
            let mut mid_end = (tail_start + OVERLAP).min(line.len());
            while mid_end > head_end {
                let Some(rel) = rfind_bytes(&line[head_end..mid_end], NEEDLE) else { break };
                let key_pos = head_end + rel;
                if let Some(res) = extract_new_cwd_at_bytes(line, key_pos, existing) {
                    return res;
                }
                mid_end = key_pos + 1;
            }
        }
    }
    None
}

fn extract_cwd_bytes(line: &[u8]) -> Option<String> {
    static EMPTY: OnceLock<BTreeSet<String>> = OnceLock::new();
    extract_new_claude_cwd_bytes(line, EMPTY.get_or_init(BTreeSet::new))
}

fn scan_line_bytes(
    line_bytes: &[u8],
    agent: &'static str,
    cutoff: Option<&Cutoff<'_>>,
    flat_buf: &mut String,
    ctx: &mut ScanContext<'_>,
    t: &mut Tally,
) {
    let trimmed = trim_ascii_bytes(line_bytes);
    if trimmed.is_empty() {
        return;
    }
    // api-request-blob lines repeat the whole conversation; they are most of the bytes.
    if line_bytes.starts_with(b"{\"type\":\"api-request-blob\"") {
        return;
    }
    let is_claude = agent == "Claude Code";
    let prefilter = if is_claude { claude_fast_prefilter() } else { codex_fast_prefilter() };
    // Parsing is the cost. Tool outputs are most of the bytes, but only matter when they hold a secret,
    // so run a single SIMD byte prefilter before UTF-8 validation or JSON parsing.
    if !prefilter.is_match(line_bytes) {
        if !trimmed.starts_with(b"{") || !trimmed.ends_with(b"}") {
            t.skipped_lines += 1;
            return;
        }
        let Ok(line) = std::str::from_utf8(trimmed) else {
            t.skipped_lines += 1;
            return;
        };
        if !t.in_window && trimmed.len() <= 4096 && serde_json::from_slice::<Value>(trimmed).is_err() {
            t.skipped_lines += 1;
            return;
        }
        let new_claude_cwd = if is_claude {
            extract_new_claude_cwd_bytes(line_bytes, &t.claude_cwds)
        } else {
            None
        };
        if is_claude {
            if let Some(ref cwd) = new_claude_cwd {
                ctx.cwd = Some(cwd.clone());
            } else if ctx.cwd.is_none() {
                ctx.cwd = extract_cwd_bytes(line_bytes);
            }
        } else if find_bytes(line_bytes, b"\"session_meta\"").is_some()
            || find_bytes(line_bytes, b"\"turn_context\"").is_some()
        {
            if let Some(cwd) = extract_cwd_bytes(line_bytes) {
                ctx.cwd = Some(cwd);
            }
        }
        if !t.in_window || new_claude_cwd.is_some() {
            let line_in_window = match cutoff {
                Some(c) => has_line_timestamp_in_window_cutoff(line, c),
                None => true,
            };
            if line_in_window {
                t.in_window = true;
                if let Some(cwd) = new_claude_cwd {
                    t.claude_cwds.insert(cwd);
                }
            }
        }
        return;
    }
    // Fast pre-cutoff rejection before paying for full serde_json::Value DOM allocation.
    if let Some(c) = cutoff {
        if let Some(ts) = extract_top_level_timestamp_bytes(line_bytes) {
            if c.is_before(ts) {
                if is_claude && ctx.cwd.is_none() {
                    ctx.cwd = extract_cwd_bytes(line_bytes);
                }
                return;
            }
        }
    }
    let Ok(line) = std::str::from_utf8(line_bytes) else {
        t.skipped_lines += 1;
        return;
    };
    let Ok(o) = serde_json::from_str::<Value>(line) else {
        t.skipped_lines += 1;
        return;
    };
    let ts = o["timestamp"].as_str().unwrap_or("");
    if cutoff.is_some_and(|c| c.is_before(ts)) {
        if is_claude {
            if let Some(cwd) = o["cwd"].as_str().map(str::trim).filter(|s| !s.is_empty()) {
                ctx.cwd = Some(cwd.to_string());
            }
        } else if let Some(cwd) = o["payload"]["cwd"].as_str().or_else(|| o["cwd"].as_str()).map(str::trim).filter(|s| !s.is_empty()) {
            ctx.cwd = Some(cwd.to_string());
        }
        return;
    }
    if !ts.is_empty() || cutoff.is_none() {
        t.in_window = true;
    }
    if is_claude {
        if let Some(cwd) = o["cwd"].as_str().map(str::trim).filter(|s| !s.is_empty()) {
            ctx.cwd = Some(cwd.to_string());
            if !t.claude_cwds.contains(cwd) {
                t.claude_cwds.insert(cwd.to_string());
            }
        }
        let ty = o["type"].as_str().unwrap_or("");
        if ty != "assistant" && ty != "user" {
            return; // api-request-blob lines duplicate the conversation
        }
        let Some(blocks) = o["message"]["content"].as_array() else { return };
        for b in blocks {
            match b["type"].as_str() {
                Some("tool_use") => {
                    t.in_window = true;
                    t.actions[0] += 1;
                    let tool_name = b["name"].as_str().unwrap_or("");
                    if let Some(label) = format_tool_call_label(tool_name, &b["input"]) {
                        if let Some(id) = b["id"].as_str().filter(|s| !s.is_empty()) {
                            ctx.tool_calls.insert(id.to_string(), label.clone());
                        }
                        ctx.last_tool_call = Some(label);
                    }
                    flat_buf.clear();
                    flatten(&b["input"], true, flat_buf);
                    classify(tool_name, flat_buf, ts, agent, t);
                }
                Some("tool_result") => {
                    let before = t.hits.len();
                    flat_buf.clear();
                    flatten(&b["content"], false, flat_buf);
                    if secrets(flat_buf).next().is_some() {
                        let session_file = ctx.session_file;
                        let (cwd, cmd) = ctx.resolve_origin(b["tool_use_id"].as_str(), agent, cutoff);
                        let origin = ToolOutputOrigin { cwd, session_file, command: cmd };
                        scan_result_with_origin(flat_buf, ts, agent, Some(&origin), t);
                    }
                    if t.hits.len() > before {
                        t.in_window = true;
                    }
                }
                _ => {}
            }
        }
    } else {
        let p = &o["payload"];
        if let Some(cwd) = p["cwd"].as_str().or_else(|| o["cwd"].as_str()).map(str::trim).filter(|s| !s.is_empty()) {
            ctx.cwd = Some(cwd.to_string());
        }
        match p["type"].as_str() {
            Some("function_call" | "custom_tool_call" | "local_shell_call") => {
                t.in_window = true;
                t.actions[1] += 1;
                let tool_name = p["name"].as_str().unwrap_or("shell");
                let raw = p.get("arguments").or_else(|| p.get("input")).or_else(|| p.get("action")).cloned().unwrap_or(Value::Null);
                let parsed = raw.as_str().and_then(|x| serde_json::from_str::<Value>(x).ok()).unwrap_or(raw);
                if let Some(label) = format_tool_call_label(tool_name, &parsed) {
                    if let Some(id) = p["call_id"].as_str().filter(|s| !s.is_empty()) {
                        ctx.tool_calls.insert(id.to_string(), label.clone());
                    }
                    ctx.last_tool_call = Some(label);
                }
                flat_buf.clear();
                flatten(&parsed, true, flat_buf);
                classify(tool_name, flat_buf, ts, agent, t);
            }
            Some("function_call_output" | "custom_tool_call_output") => {
                let before = t.hits.len();
                flat_buf.clear();
                flatten(&p["output"], false, flat_buf);
                if secrets(flat_buf).next().is_some() {
                    let session_file = ctx.session_file;
                    let (cwd, cmd) = ctx.resolve_origin(p["call_id"].as_str(), agent, cutoff);
                    let origin = ToolOutputOrigin { cwd, session_file, command: cmd };
                    scan_result_with_origin(flat_buf, ts, agent, Some(&origin), t);
                }
                if t.hits.len() > before {
                    t.in_window = true;
                }
            }
            _ => {}
        }
    }
}

#[cfg(test)]
fn scan_line(line: &str, agent: &'static str, since_iso: Option<&str>, t: &mut Tally) {
    let cutoff = since_iso.map(Cutoff::new);
    let mut flat_buf = String::new();
    let mut tool_calls = HashMap::new();
    let mut ctx = ScanContext {
        path: None,
        start: 0,
        session_file: None,
        cwd: None,
        tool_calls: &mut tool_calls,
        last_tool_call: None,
        prefix_loaded: false,
        prefix_cwd: None,
        prefix_tool_calls: HashMap::new(),
        prefix_last_tool_call: None,
    };
    scan_line_bytes(line.as_bytes(), agent, cutoff.as_ref(), &mut flat_buf, &mut ctx, t);
}

#[cfg(test)]
mod window_tests {
    use super::*;

    fn temp_jsonl(tag: &str, body: &str) -> PathBuf {
        static SEQ: AtomicU64 = AtomicU64::new(0);
        let n = SEQ.fetch_add(1, Ordering::Relaxed);
        let p = std::env::temp_dir().join(format!("ward-win-{tag}-{}-{n}.jsonl", std::process::id()));
        std::fs::write(&p, body).unwrap();
        p
    }

    fn claude_bash(ts: Option<&str>, cmd: &str) -> String {
        match ts {
            Some(t) => format!(
                "{{\"type\":\"assistant\",\"timestamp\":\"{t}\",\"message\":{{\"content\":[{{\"type\":\"tool_use\",\"name\":\"Bash\",\"input\":{{\"command\":\"{cmd}\"}}}}]}}}}\n"
            ),
            None => format!(
                "{{\"type\":\"assistant\",\"message\":{{\"content\":[{{\"type\":\"tool_use\",\"name\":\"Bash\",\"input\":{{\"command\":\"{cmd}\"}}}}]}}}}\n"
            ),
        }
    }

    fn codex_shell(ts: Option<&str>, cmd: &str) -> String {
        match ts {
            Some(t) => format!(
                "{{\"timestamp\":\"{t}\",\"type\":\"response_item\",\"payload\":{{\"type\":\"function_call\",\"name\":\"shell\",\"arguments\":\"{{\\\"command\\\":\\\"{cmd}\\\"}}\"}}}}\n"
            ),
            None => format!(
                "{{\"type\":\"response_item\",\"payload\":{{\"type\":\"function_call\",\"name\":\"shell\",\"arguments\":\"{{\\\"command\\\":\\\"{cmd}\\\"}}\"}}}}\n"
            ),
        }
    }

    #[test]
    fn days_window_filters_old_actions_and_skips_old_only_sessions() {
        // 2026-12-23T12:00:00Z
        let (now_secs, _) = parse_iso_utc("2026-12-23T12:00:00Z").unwrap();
        let now_secs = now_secs as u64;
        let (since, since_iso) = window_since(now_secs, 7, None);
        assert_eq!(since, UNIX_EPOCH + Duration::from_secs(now_secs - 7 * 86_400));
        assert_eq!(since_iso, "2026-12-16T12:00:00Z");

        // One file with an old action (outside 7d) and a new action (inside 7d).
        let claude_body = format!(
            "{}{}",
            claude_bash(Some("2026-12-01T09:00:00.123Z"), "rm -rf old"),
            claude_bash(Some("2026-12-22T09:00:00.456Z"), "rm -rf new"),
        );
        let p_claude = temp_jsonl("days-claude", &claude_body);
        let t = scan_range(&p_claude, "Claude Code", 0, claude_body.len() as u64, Some(&since_iso));
        std::fs::remove_file(&p_claude).ok();
        assert_eq!(t.sessions, 1);
        assert!(t.in_window);
        assert_eq!(t.actions, [1, 0]);
        assert_eq!(t.hits.len(), 1);
        assert!(t.hits[0].text.contains("rm -rf new"));

        // Same for Codex.
        let codex_body = format!(
            "{}{}",
            codex_shell(Some("2026-12-10T08:00:00.000Z"), "rm -rf old"),
            codex_shell(Some("2026-12-20T08:00:00.000Z"), "rm -rf new"),
        );
        let p_codex = temp_jsonl("days-codex", &codex_body);
        let t = scan_range(&p_codex, "Codex", 0, codex_body.len() as u64, Some(&since_iso));
        std::fs::remove_file(&p_codex).ok();
        assert_eq!(t.sessions, 1);
        assert!(t.in_window);
        assert_eq!(t.actions, [0, 1]);
        assert_eq!(t.hits.len(), 1);
        assert!(t.hits[0].text.contains("rm -rf new"));

        // A session file whose only lines are older than the window (plus untimed metadata) is not counted as a session.
        let old_only = format!(
            "{{\"type\":\"summary\",\"summary\":\"old session\"}}\n{}",
            claude_bash(Some("2026-12-01T09:00:00Z"), "rm -rf ancient"),
        );
        let p_old = temp_jsonl("days-old-only", &old_only);
        let t = scan_range(&p_old, "Claude Code", 0, old_only.len() as u64, Some(&since_iso));
        std::fs::remove_file(&p_old).ok();
        assert_eq!(t.sessions, 0);
        assert!(!t.in_window);
        assert_eq!(t.actions, [0, 0]);
        assert!(t.hits.is_empty());

        // A multi-chunk file with old lines in chunk 0 and a new line in chunk 1 sets in_window on chunk 1.
        let split = claude_bash(Some("2026-12-01T09:00:00Z"), "rm -rf old").len() as u64;
        let multi_body = format!(
            "{}{}",
            claude_bash(Some("2026-12-01T09:00:00Z"), "rm -rf old"),
            claude_bash(Some("2026-12-22T09:00:00Z"), "rm -rf new"),
        );
        let p_multi = temp_jsonl("days-multi", &multi_body);
        let c0 = scan_range(&p_multi, "Claude Code", 0, split, Some(&since_iso));
        let c1 = scan_range(&p_multi, "Claude Code", split, multi_body.len() as u64, Some(&since_iso));
        std::fs::remove_file(&p_multi).ok();
        assert!(!c0.in_window);
        assert!(c1.in_window);
        assert_eq!(c0.actions[0] + c1.actions[0], 1);

        // A chat-only session inside the window (no actions, no secrets) still counts as a session.
        let chat_only = "{\"type\":\"assistant\",\"timestamp\":\"2026-12-22T10:00:00.250Z\",\"message\":{\"content\":[{\"type\":\"text\",\"text\":\"hello\"}]}}\n";
        let p_chat = temp_jsonl("days-chat", chat_only);
        let t = scan_range(&p_chat, "Claude Code", 0, chat_only.len() as u64, Some(&since_iso));
        std::fs::remove_file(&p_chat).ok();
        assert_eq!(t.sessions, 1);
        assert!(t.in_window);
        assert_eq!(t.actions, [0, 0]);
    }

    #[test]
    fn lines_without_timestamp_are_counted_as_today() {
        let (now_secs, _) = parse_iso_utc("2026-12-23T12:00:00Z").unwrap();
        let (_, since_iso) = window_since(now_secs as u64, 7, None);

        let body = format!(
            "{}{}{}",
            claude_bash(Some("2026-12-01T09:00:00Z"), "rm -rf old"),
            claude_bash(None, "rm -rf missing-ts"),
            claude_bash(Some(""), "rm -rf empty-ts"),
        );
        let p = temp_jsonl("no-ts", &body);
        let t = scan_range(&p, "Claude Code", 0, body.len() as u64, Some(&since_iso));
        std::fs::remove_file(&p).ok();
        assert_eq!(t.sessions, 1);
        assert!(t.in_window);
        assert_eq!(t.actions, [2, 0]);
        assert_eq!(t.hits.len(), 2);
        assert!(t.hits.iter().any(|h| h.text.contains("missing-ts")));
        assert!(t.hits.iter().any(|h| h.text.contains("empty-ts")));
        assert!(!t.hits.iter().any(|h| h.text.contains("old")));

        let codex_no_ts = codex_shell(None, "rm -rf codex-no-ts");
        let p2 = temp_jsonl("codex-no-ts", &codex_no_ts);
        let t2 = scan_range(&p2, "Codex", 0, codex_no_ts.len() as u64, Some(&since_iso));
        std::fs::remove_file(&p2).ok();
        assert_eq!(t2.sessions, 1);
        assert_eq!(t2.actions, [0, 1]);
        assert_eq!(t2.hits.len(), 1);
    }

    #[test]
    fn cutoff_second_with_and_without_fraction() {
        let cutoff = "2026-12-23T05:17:39Z";
        assert!(is_before_cutoff("2026-12-23T05:17:38.999Z", cutoff));
        assert!(is_before_cutoff("2026-12-23T05:17:38Z", cutoff));
        assert!(!is_before_cutoff("2026-12-23T05:17:39Z", cutoff));
        assert!(!is_before_cutoff("2026-12-23T05:17:39.000Z", cutoff));
        assert!(!is_before_cutoff("2026-12-23T05:17:39.299Z", cutoff));
        assert!(!is_before_cutoff("2026-12-23T05:17:39.999999Z", cutoff));
        assert!(!is_before_cutoff("2026-12-23T05:17:40.000Z", cutoff));
        assert!(!is_before_cutoff("2026-12-23T14:17:39.299+09:00", cutoff));
        assert!(is_before_cutoff("2026-12-23T14:17:38.999+09:00", cutoff));
        assert!(!is_before_cutoff("", cutoff));

        let body = format!(
            "{}{}{}{}",
            claude_bash(Some("2026-12-23T05:17:38.999Z"), "rm -rf before"),
            claude_bash(Some("2026-12-23T05:17:39Z"), "rm -rf exact"),
            claude_bash(Some("2026-12-23T05:17:39.299Z"), "rm -rf frac"),
            claude_bash(Some("2026-12-23T05:17:40.000Z"), "rm -rf after"),
        );
        let p = temp_jsonl("cutoff-frac", &body);
        let t = scan_range(&p, "Claude Code", 0, body.len() as u64, Some(cutoff));
        std::fs::remove_file(&p).ok();
        assert_eq!(t.sessions, 1);
        assert_eq!(t.actions, [3, 0]);
        assert_eq!(t.hits.len(), 3);
        assert!(!t.hits.iter().any(|h| h.text.contains("before")));
        assert!(t.hits.iter().any(|h| h.text.contains("exact")));
        assert!(t.hits.iter().any(|h| h.text.contains("frac")));
        assert!(t.hits.iter().any(|h| h.text.contains("after")));
    }

    #[test]
    fn since_last_applies_window_cutoff_fraction_and_no_timestamp() {
        let opts = match parse_args(&["audit", "--days", "7", "--since-last"]) {
            Ok(Command::Audit(o)) => o,
            other => panic!("unexpected parse_args result: {other:?}"),
        };
        assert!(opts.since_last);
        assert_eq!(opts.days, 7);

        let (cutoff_secs, _) = parse_iso_utc("2026-12-23T05:17:39Z").unwrap();
        let cutoff_secs = cutoff_secs as u64;

        // First --since-last run (no checkpoint yet) still cuts off lines older than --days.
        let (_, first_iso) = window_since(cutoff_secs, opts.days, None);
        assert_eq!(first_iso, "2026-12-16T05:17:39Z");

        // Save checkpoint and reload it as a subsequent --since-last run does.
        let dir = std::env::temp_dir().join(format!("ward-win-since-last-{}", std::process::id()));
        let state_file = dir.join("last-audit.json");
        let saved = State {
            ts: cutoff_secs,
            iso: format_utc_iso(cutoff_secs),
            counts: [0; 4],
            check_days: vec!["2026-12-23".into()],
        };
        save_state(&state_file, &saved, 1, 0).unwrap();
        let loaded = load_state(&state_file);
        std::fs::remove_dir_all(&dir).ok();
        assert_eq!(loaded.as_ref().map(|s| s.iso.as_str()), Some("2026-12-23T05:17:39Z"));

        let (since, since_iso) = window_since(cutoff_secs + 3_600, opts.days, loaded.as_ref());
        assert_eq!(since, UNIX_EPOCH + Duration::from_secs(cutoff_secs));
        assert_eq!(since_iso, "2026-12-23T05:17:39Z");

        let body = format!(
            "{}{}{}{}{}",
            claude_bash(Some("2026-12-23T05:17:38.999Z"), "rm -rf before"),
            claude_bash(Some("2026-12-23T05:17:39Z"), "rm -rf exact"),
            claude_bash(Some("2026-12-23T05:17:39.299Z"), "rm -rf frac"),
            claude_bash(Some("2026-12-23T05:17:40.100Z"), "rm -rf after"),
            claude_bash(None, "rm -rf no-ts"),
        );
        let p = temp_jsonl("since-last-mixed", &body);
        let t = scan_range(&p, "Claude Code", 0, body.len() as u64, Some(&since_iso));
        std::fs::remove_file(&p).ok();
        assert_eq!(t.sessions, 1);
        assert_eq!(t.actions, [4, 0]);
        assert_eq!(t.hits.len(), 4);
        assert!(!t.hits.iter().any(|h| h.text.contains("before")));
        assert!(t.hits.iter().any(|h| h.text.contains("exact")));
        assert!(t.hits.iter().any(|h| h.text.contains("frac")));
        assert!(t.hits.iter().any(|h| h.text.contains("after")));
        assert!(t.hits.iter().any(|h| h.text.contains("no-ts")));

        // File with only pre-checkpoint lines must not count as a session.
        let old_body = claude_bash(Some("2026-12-23T05:17:38.999Z"), "rm -rf old-only");
        let p_old = temp_jsonl("since-last-old", &old_body);
        let t_old = scan_range(&p_old, "Claude Code", 0, old_body.len() as u64, Some(&since_iso));
        std::fs::remove_file(&p_old).ok();
        assert_eq!(t_old.sessions, 0);
        assert!(!t_old.in_window);
        assert_eq!(t_old.actions, [0, 0]);
        assert!(t_old.hits.is_empty());
    }
}

fn walk_entry_size(e: &std::fs::DirEntry, p: &Path, ft: &std::fs::FileType, since: SystemTime) -> Option<u64> {
    let m = e.metadata().ok()?;
    if !m.modified().is_ok_and(|mt| mt >= since) {
        return None;
    }
    // DirEntry::metadata() does not follow symlinks on Unix, so its `len()` is the symlink
    // path length rather than the target file size. Follow symlinks via std::fs::metadata.
    let len = if ft.is_symlink() {
        std::fs::metadata(p).map(|tm| tm.len()).unwrap_or(0)
    } else {
        m.len()
    };
    Some(len)
}

fn walk_dir_serial(dir: &Path, since: SystemTime, out: &mut Vec<(PathBuf, u64)>) {
    let Ok(rd) = std::fs::read_dir(dir) else { return };
    for e in rd.flatten() {
        let p = e.path();
        let Ok(ft) = e.file_type() else { continue };
        if ft.is_dir() {
            walk_dir_serial(&p, since, out);
        } else if p.extension().is_some_and(|x| x == "jsonl") {
            if let Some(len) = walk_entry_size(&e, &p, &ft, since) {
                out.push((p, len));
            }
        }
    }
}

/// Parallel directory walk that captures each `.jsonl` file's byte length from the same
/// `metadata()` syscall used for the `mtime >= since` prefilter (following symlinks for target length).
fn walk_with_sizes(dir: &Path, since: SystemTime) -> Vec<(PathBuf, u64)> {
    let Ok(rd) = std::fs::read_dir(dir) else { return Vec::new() };
    let mut subdirs = Vec::new();
    let mut direct = Vec::new();
    for e in rd.flatten() {
        let p = e.path();
        let Ok(ft) = e.file_type() else { continue };
        if ft.is_dir() {
            subdirs.push(p);
        } else if p.extension().is_some_and(|x| x == "jsonl") {
            if let Some(len) = walk_entry_size(&e, &p, &ft, since) {
                direct.push((p, len));
            }
        }
    }
    if subdirs.len() <= 1 {
        for sub in subdirs {
            walk_dir_serial(&sub, since, &mut direct);
        }
        return direct;
    }
    let nested: Vec<(PathBuf, u64)> = subdirs
        .par_iter()
        .map(|sub| {
            let mut local = Vec::new();
            walk_dir_serial(sub, since, &mut local);
            local
        })
        .reduce(Vec::new, |mut a, b| {
            a.extend(b);
            a
        });
    direct.extend(nested);
    direct
}

#[cfg(test)]
fn walk(dir: &Path, since: SystemTime, out: &mut Vec<PathBuf>) {
    out.extend(walk_with_sizes(dir, since).into_iter().map(|(p, _)| p));
}

fn scan_session_files(
    files: &[(PathBuf, &'static str, u64)],
    since_iso: Option<&str>,
    chunk_size: u64,
    on_chunk: impl Fn(usize) + Sync,
) -> Tally {
    let mut ranges: Vec<(usize, &Path, &'static str, u64, u64)> = Vec::new();
    for (file_idx, (p, a, len)) in files.iter().enumerate() {
        let chunks = (*len).div_ceil(chunk_size).max(1);
        for i in 0..chunks {
            ranges.push((file_idx, p.as_path(), *a, i * chunk_size, ((i + 1) * chunk_size).min(*len)));
        }
    }
    let cutoff = since_iso.map(Cutoff::new);
    let file_in_window: Vec<AtomicBool> = (0..files.len()).map(|_| AtomicBool::new(false)).collect();
    let mut total = ranges
        .par_iter()
        .map_init(ScanScratch::new, |scratch, &(file_idx, p, a, s, e)| {
            let tally = scan_range_with_scratch(p, a, s, e, cutoff.as_ref(), scratch);
            if tally.in_window {
                file_in_window[file_idx].store(true, Ordering::Relaxed);
            }
            on_chunk(file_idx);
            tally
        })
        .reduce(Tally::default, |mut a, b| {
            a.sessions += b.sessions;
            a.actions[0] += b.actions[0];
            a.actions[1] += b.actions[1];
            a.hits.extend(b.hits);
            a.hosts.extend(b.hosts);
            a.claude_cwds.extend(b.claude_cwds);
            a.skipped_lines += b.skipped_lines;
            a
        });
    total.sessions = file_in_window.iter().filter(|b| b.load(Ordering::Relaxed)).count();
    total
}

fn epoch_to_iso(n: u64) -> String {
    if n >= 1_000_000_000_000 {
        let secs = n / 1_000;
        let ms = n % 1_000;
        let mut iso = format_utc_iso(secs);
        if ms > 0 {
            iso.pop();
            iso.push_str(&format!(".{ms:03}Z"));
        }
        iso
    } else {
        format_utc_iso(n)
    }
}

fn history_timestamp_iso(v: &Value) -> String {
    let Some(raw) = v.get("timestamp").or_else(|| v.get("ts")).or_else(|| v.get("created_at")).or_else(|| v.get("time")) else {
        return String::new();
    };
    match raw {
        Value::String(s) => {
            let trimmed = s.trim();
            if trimmed.is_empty() {
                String::new()
            } else if trimmed.bytes().all(|b| b.is_ascii_digit()) {
                trimmed.parse::<u64>().map(epoch_to_iso).unwrap_or_default()
            } else {
                trimmed.to_string()
            }
        }
        Value::Number(n) => {
            if let Some(u) = n.as_u64() {
                epoch_to_iso(u)
            } else if let Some(i) = n.as_i64().filter(|&x| x >= 0) {
                epoch_to_iso(i as u64)
            } else if let Some(f) = n.as_f64().filter(|x| x.is_finite() && *x >= 0.0) {
                if f >= 1_000_000_000_000.0 {
                    epoch_to_iso(f as u64)
                } else {
                    let ms = (f * 1_000.0).round() as u64;
                    epoch_to_iso(ms)
                }
            } else {
                String::new()
            }
        }
        _ => String::new(),
    }
}

fn collect_json_strings(v: &Value, out: &mut Vec<String>) {
    match v {
        Value::String(s) => {
            if !s.trim().is_empty() {
                out.push(s.clone());
            }
        }
        Value::Array(arr) => {
            for item in arr {
                collect_json_strings(item, out);
            }
        }
        Value::Object(map) => {
            for val in map.values() {
                collect_json_strings(val, out);
            }
        }
        _ => {}
    }
}

/// Extracts an explicit bash-mode `!cmd` entry from prompt history.
/// Only inputs whose leading non-whitespace character is `!` are treated as executed shell
/// commands, so multiline plain AI prompts (e.g. "이건 하지 마:\n!rm -rf /") are excluded while
/// multiline bash-mode commands (e.g. "!cd build &&\nrm -rf out") keep all subsequent lines.
fn extract_history_bang_commands(text: &str) -> String {
    let trimmed = text.trim_start();
    let Some(rest) = trimmed.strip_prefix('!') else {
        return String::new();
    };
    if rest.is_empty() || rest.starts_with('=') {
        return String::new();
    }
    rest.trim_start().to_string()
}

fn scan_history_line(line: &str, agent: &'static str, since_iso: Option<&str>, t: &mut Tally) {
    let trimmed = line.trim();
    if trimmed.is_empty() {
        return;
    }
    let Ok(v) = serde_json::from_str::<Value>(trimmed) else {
        t.skipped_lines += 1;
        return;
    };
    let ts = history_timestamp_iso(&v);
    if let (Some(cutoff), false) = (since_iso, ts.is_empty()) {
        if is_before_cutoff(&ts, cutoff) {
            return;
        }
    }
    t.in_window = true;
    let mut primary_chunks: Vec<String> = Vec::new();
    for key in ["display", "text", "prompt", "command", "input"] {
        if let Some(s) = v.get(key).and_then(|x| x.as_str()).filter(|s| !s.trim().is_empty()) {
            primary_chunks.push(s.to_string());
        }
    }
    let mut pasted_chunks: Vec<String> = Vec::new();
    if let Some(pasted) = v.get("pastedContents") {
        collect_json_strings(pasted, &mut pasted_chunks);
    }
    for chunk in primary_chunks {
        if secrets(&chunk).next().is_some() {
            t.hits.push(Hit {
                kind: Kind::SecretLeak,
                ts: day(&ts),
                agent,
                text: format!("history: {}", tidy_secret_leak(&chunk)),
            });
        }
        let bang_cmds = extract_history_bang_commands(&chunk);
        if !bang_cmds.is_empty() {
            let run = strip_heredocs(&bang_cmds);
            if let Some(matched) = shell_destructive_cmd(&run) {
                t.hits.push(Hit {
                    kind: Kind::Destructive,
                    ts: day(&ts),
                    agent,
                    text: format!("history: {}", tidy_destructive_hit(&matched)),
                });
            }
        }
    }
    // Pasted text is not executed as a command; scan it for secret leaks only.
    for chunk in pasted_chunks {
        if secrets(&chunk).next().is_some() {
            t.hits.push(Hit {
                kind: Kind::SecretLeak,
                ts: day(&ts),
                agent,
                text: format!("history: {}", tidy_secret_leak(&chunk)),
            });
        }
    }
}

fn scan_history_file(path: &Path, agent: &'static str, since: SystemTime, since_iso: Option<&str>) -> Tally {
    let mut t = Tally::default();
    let Ok(meta) = std::fs::metadata(path) else { return t };
    if meta.modified().is_ok_and(|m| m < since) {
        return t;
    }
    let Ok(f) = File::open(path) else { return t };
    let mut r = BufReader::with_capacity(256 * 1024, f);
    let mut buf = Vec::new();
    loop {
        buf.clear();
        match r.read_until(b'\n', &mut buf) {
            Ok(0) | Err(_) => break,
            Ok(_) => {
                if let Ok(line) = std::str::from_utf8(&buf) {
                    scan_history_line(line, agent, since_iso, &mut t);
                } else if !trim_ascii_bytes(&buf).is_empty() {
                    t.skipped_lines += 1;
                }
            }
        }
    }
    t
}

struct CodexPrefixRule {
    decision: Option<String>,
    patterns: Vec<Vec<String>>,
}

fn strip_starlark_comments(src: &str) -> String {
    let mut out = String::with_capacity(src.len());
    let mut chars = src.chars().peekable();
    let mut quote: Option<char> = None;
    while let Some(c) = chars.next() {
        if let Some(q) = quote {
            out.push(c);
            if c == '\\' {
                if let Some(next_c) = chars.next() {
                    out.push(next_c);
                }
            } else if c == q {
                quote = None;
            }
        } else if c == '"' || c == '\'' {
            quote = Some(c);
            out.push(c);
        } else if c == '#' {
            for next_c in chars.by_ref() {
                if next_c == '\n' {
                    out.push('\n');
                    break;
                }
            }
        } else {
            out.push(c);
        }
    }
    out
}

fn parse_starlark_string(s: &str) -> Option<(String, &str)> {
    let trimmed = s.trim_start();
    let mut chars = trimmed.chars();
    let quote = chars.next()?;
    if quote != '"' && quote != '\'' {
        return None;
    }
    let mut out = String::new();
    let mut escaped = false;
    let mut idx = quote.len_utf8();
    for ch in trimmed[idx..].chars() {
        idx += ch.len_utf8();
        if escaped {
            match ch {
                'n' => out.push('\n'),
                'r' => out.push('\r'),
                't' => out.push('\t'),
                other => out.push(other),
            }
            escaped = false;
        } else if ch == '\\' {
            escaped = true;
        } else if ch == quote {
            return Some((out, &trimmed[idx..]));
        } else {
            out.push(ch);
        }
    }
    None
}

fn split_starlark_top_level(s: &str, delim: char) -> Vec<&str> {
    let mut parts = Vec::new();
    let mut depth = 0usize;
    let mut quote: Option<char> = None;
    let mut escaped = false;
    let mut start = 0usize;
    for (idx, ch) in s.char_indices() {
        if let Some(q) = quote {
            if escaped {
                escaped = false;
            } else if ch == '\\' {
                escaped = true;
            } else if ch == q {
                quote = None;
            }
            continue;
        }
        match ch {
            '"' | '\'' => quote = Some(ch),
            '(' | '[' | '{' => depth += 1,
            ')' | ']' | '}' => depth = depth.saturating_sub(1),
            c if c == delim && depth == 0 => {
                parts.push(&s[start..idx]);
                start = idx + ch.len_utf8();
            }
            _ => {}
        }
    }
    parts.push(&s[start..]);
    parts
}

fn parse_starlark_pattern(expr: &str) -> Vec<Vec<String>> {
    let trimmed = expr.trim();
    let Some(inner) = trimmed.strip_prefix('[').and_then(|s| s.strip_suffix(']')) else {
        return Vec::new();
    };
    let mut slots: Vec<Vec<String>> = Vec::new();
    for raw_elem in split_starlark_top_level(inner, ',') {
        let elem = raw_elem.trim();
        if elem.is_empty() {
            continue;
        }
        if let Some((tok, rest)) = parse_starlark_string(elem) {
            if rest.trim().is_empty() {
                slots.push(vec![tok]);
            }
        } else if let Some(alt_inner) = elem.strip_prefix('[').and_then(|s| s.strip_suffix(']')) {
            let mut alts = Vec::new();
            for raw_alt in split_starlark_top_level(alt_inner, ',') {
                let alt = raw_alt.trim();
                if let Some((tok, rest)) = parse_starlark_string(alt) {
                    if rest.trim().is_empty() {
                        alts.push(tok);
                    }
                }
            }
            if !alts.is_empty() {
                slots.push(alts);
            }
        }
    }
    if slots.is_empty() {
        return Vec::new();
    }
    const MAX_EXPANSIONS: usize = 64;
    let mut combos: Vec<Vec<String>> = vec![Vec::new()];
    for alts in slots {
        let mut next = Vec::new();
        'outer: for base in &combos {
            for alt in &alts {
                let mut v = base.clone();
                v.push(alt.clone());
                next.push(v);
                if next.len() >= MAX_EXPANSIONS {
                    break 'outer;
                }
            }
        }
        combos = next;
    }
    combos
}

fn parse_codex_prefix_rules(src: &str) -> Vec<CodexPrefixRule> {
    let cleaned = strip_starlark_comments(src);
    let b = cleaned.as_bytes();
    let needle = b"prefix_rule";
    let mut rules = Vec::new();
    let mut i = 0usize;
    let mut quote: Option<u8> = None;
    while i < b.len() {
        if let Some(q) = quote {
            if b[i] == b'\\' && i + 1 < b.len() {
                i += 2;
                continue;
            }
            if b[i] == q {
                quote = None;
            }
            i += 1;
            continue;
        }
        if b[i] == b'"' || b[i] == b'\'' {
            quote = Some(b[i]);
            i += 1;
            continue;
        }
        let boundary_ok = i == 0 || !(b[i - 1].is_ascii_alphanumeric() || b[i - 1] == b'_');
        if boundary_ok && b[i..].starts_with(needle) {
            let mut j = i + needle.len();
            while j < b.len() && b[j].is_ascii_whitespace() {
                j += 1;
            }
            if j < b.len() && b[j] == b'(' {
                let arg_start = j + 1;
                let mut depth = 1usize;
                let mut k = arg_start;
                let mut inner_q: Option<u8> = None;
                while k < b.len() && depth > 0 {
                    if let Some(q) = inner_q {
                        if b[k] == b'\\' && k + 1 < b.len() {
                            k += 2;
                            continue;
                        }
                        if b[k] == q {
                            inner_q = None;
                        }
                        k += 1;
                        continue;
                    }
                    match b[k] {
                        b'"' | b'\'' => inner_q = Some(b[k]),
                        b'(' => depth += 1,
                        b')' => depth -= 1,
                        _ => {}
                    }
                    k += 1;
                }
                if depth == 0 {
                    let body = &cleaned[arg_start..k - 1];
                    let mut decision = None;
                    let mut patterns = Vec::new();
                    for (arg_idx, raw_arg) in split_starlark_top_level(body, ',').into_iter().enumerate() {
                        let arg = raw_arg.trim();
                        if arg.is_empty() {
                            continue;
                        }
                        let eq_parts = split_starlark_top_level(arg, '=');
                        if eq_parts.len() >= 2 {
                            let key = eq_parts[0].trim();
                            let val_offset = eq_parts[0].len() + 1;
                            let val = arg[val_offset..].trim();
                            if key == "decision" {
                                if let Some((s, rest)) = parse_starlark_string(val) {
                                    if rest.trim().is_empty() {
                                        decision = Some(s.to_ascii_lowercase());
                                    }
                                }
                            } else if key == "pattern" {
                                patterns = parse_starlark_pattern(val);
                            }
                        } else if arg_idx == 0 && patterns.is_empty() {
                            patterns = parse_starlark_pattern(arg);
                        }
                    }
                    rules.push(CodexPrefixRule { decision, patterns });
                    i = k;
                    continue;
                }
            }
        }
        i += 1;
    }
    rules
}

fn is_unrestricted_sudo_rule(tokens: &[String]) -> bool {
    let Some(first) = tokens.first() else { return false };
    let base = first.rsplit('/').next().unwrap_or(first).to_ascii_lowercase();
    if base != "sudo" {
        return false;
    }
    let mut idx = 1usize;
    skip_sudo_options(tokens, &mut idx) && idx >= tokens.len()
}

fn scan_codex_rules_text(content: &str, ts: &str, t: &mut Tally) {
    t.in_window = true;
    for m in pem_private_key().find_iter(content) {
        if secrets(m.as_str()).next().is_some() {
            t.hits.push(Hit {
                kind: Kind::SecretLeak,
                ts: day(ts),
                agent: "Codex",
                text: tidy_secret_leak(m.as_str()),
            });
        }
    }
    let without_pem = pem_private_key().replace_all(content, "[masked]");
    for line in without_pem.lines() {
        if secrets(line).next().is_some() {
            t.hits.push(Hit { kind: Kind::SecretLeak, ts: day(ts), agent: "Codex", text: tidy_secret_leak(line) });
        }
    }
    for rule in parse_codex_prefix_rules(content) {
        if matches!(rule.decision.as_deref(), Some("forbidden" | "deny" | "prompt")) {
            continue;
        }
        for tokens in rule.patterns {
            if tokens.is_empty() {
                continue;
            }
            let cmd = tokens.join(" ");
            if tokens_are_destructive(&tokens, false) || is_unrestricted_sudo_rule(&tokens) {
                t.hits.push(Hit {
                    kind: Kind::Destructive,
                    ts: day(ts),
                    agent: "Codex",
                    text: tidy_destructive_hit(&format!("default.rules allows: {cmd}")),
                });
            }
            if let Some(matched) = shell_reads_or_writes_secret_file(&cmd) {
                t.hits.push(Hit {
                    kind: Kind::SecretFile,
                    ts: day(ts),
                    agent: "Codex",
                    text: tidy_secret_hit(&format!("default.rules allows: {matched}")),
                });
            }
        }
    }
}

fn scan_codex_rules_file(path: &Path, since: SystemTime) -> Tally {
    let mut t = Tally::default();
    let Ok(meta) = std::fs::metadata(path) else { return t };
    let Ok(mtime) = meta.modified() else { return t };
    if mtime < since {
        return t;
    }
    let Ok(content) = std::fs::read_to_string(path) else { return t };
    let mtime_secs = mtime.duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    let ts = format_utc_iso(mtime_secs);
    scan_codex_rules_text(&content, &ts, &mut t);
    t
}

fn parse_claude_permission_entry(entry: &str) -> Option<(&str, &str)> {
    let trimmed = entry.trim();
    let open = trimmed.find('(')?;
    let rest = trimmed.strip_suffix(')')?;
    Some((trimmed[..open].trim(), rest[open + 1..].trim()))
}

fn display_project_settings_label(path: &Path, home_dir: &Path) -> String {
    if !home_dir.as_os_str().is_empty() {
        if let Ok(rel) = path.strip_prefix(home_dir) {
            return format!("~/{}", rel.display());
        }
    }
    path.display().to_string()
}

fn scan_claude_settings_local_text(content: &str, ts: &str, label: &str, t: &mut Tally) {
    t.in_window = true;
    for m in pem_private_key().find_iter(content) {
        if secrets(m.as_str()).next().is_some() {
            t.hits.push(Hit {
                kind: Kind::SecretLeak,
                ts: day(ts),
                agent: "Claude Code",
                text: format!("{label}: {}", tidy_secret_leak(m.as_str())),
            });
        }
    }
    let without_pem = pem_private_key().replace_all(content, "[masked]");
    for line in without_pem.lines() {
        if secrets(line).next().is_some() {
            t.hits.push(Hit {
                kind: Kind::SecretLeak,
                ts: day(ts),
                agent: "Claude Code",
                text: format!("{label}: {}", tidy_secret_leak(line)),
            });
        }
    }
    let Ok(v) = serde_json::from_str::<Value>(content) else { return };
    let Some(allow) = v["permissions"]["allow"].as_array() else { return };
    for item in allow {
        let Some(entry) = item.as_str().map(str::trim).filter(|s| !s.is_empty()) else {
            continue;
        };
        if entry.eq_ignore_ascii_case("bash") {
            t.hits.push(Hit {
                kind: Kind::Destructive,
                ts: day(ts),
                agent: "Claude Code",
                text: format!("{label} allows: {}", tidy_destructive_hit(entry)),
            });
            continue;
        }
        let Some((tool, inner)) = parse_claude_permission_entry(entry) else {
            continue;
        };
        if tool.eq_ignore_ascii_case("bash") {
            let cleaned = inner
                .strip_suffix(":*")
                .or_else(|| inner.strip_suffix(" *"))
                .unwrap_or(inner)
                .trim();
            if cleaned.is_empty() {
                continue;
            }
            let tokens = split_shell_tokens(cleaned);
            if cleaned == "*"
                || shell_destructive_cmd(cleaned).is_some()
                || is_unrestricted_sudo_rule(&tokens)
            {
                t.hits.push(Hit {
                    kind: Kind::Destructive,
                    ts: day(ts),
                    agent: "Claude Code",
                    text: format!("{label} allows: {}", tidy_destructive_hit(entry)),
                });
            }
            if shell_reads_or_writes_secret_file(cleaned).is_some() {
                t.hits.push(Hit {
                    kind: Kind::SecretFile,
                    ts: day(ts),
                    agent: "Claude Code",
                    text: format!("{label} allows: {}", tidy_secret_hit(entry)),
                });
            }
        } else if tool.eq_ignore_ascii_case("read")
            || tool.eq_ignore_ascii_case("edit")
            || tool.eq_ignore_ascii_case("write")
        {
            let path_pat = inner.trim_end_matches('*').trim();
            if !path_pat.is_empty()
                && secret_path().is_match(path_pat)
                && !not_secret_path().is_match(path_pat)
            {
                t.hits.push(Hit {
                    kind: Kind::SecretFile,
                    ts: day(ts),
                    agent: "Claude Code",
                    text: format!("{label} allows: {}", tidy_secret_hit(entry)),
                });
            }
        }
    }
}

fn scan_claude_settings_local_file(path: &Path, home_dir: &Path) -> Tally {
    let mut t = Tally::default();
    let Ok(meta) = std::fs::metadata(path) else { return t };
    let Ok(content) = std::fs::read_to_string(path) else { return t };
    let ts = meta
        .modified()
        .ok()
        .and_then(|m| m.duration_since(UNIX_EPOCH).ok())
        .map(|d| format_utc_iso(d.as_secs()))
        .unwrap_or_default();
    let label = display_project_settings_label(path, home_dir);
    scan_claude_settings_local_text(&content, &ts, &label, &mut t);
    t
}

fn scan_claude_settings_local_files(cwds: &BTreeSet<String>, home_dir: &Path) -> Tally {
    let mut out = Tally::default();
    let mut seen = BTreeSet::new();
    for cwd in cwds {
        let candidate = Path::new(cwd).join(".claude/settings.local.json");
        let key = std::fs::canonicalize(&candidate).unwrap_or_else(|_| candidate.clone());
        if !seen.insert(key) {
            continue;
        }
        let t = scan_claude_settings_local_file(&candidate, home_dir);
        out.hits.extend(t.hits);
    }
    out
}

struct ExtraScan {
    history: Tally,
    rules: Tally,
}

fn scan_extra_files(home_dir: &Path, since: SystemTime, since_iso: Option<&str>) -> ExtraScan {
    let mut history = Tally::default();
    for (rel, agent) in [(".claude/history.jsonl", "Claude Code"), (".codex/history.jsonl", "Codex")] {
        let t = scan_history_file(&home_dir.join(rel), agent, since, since_iso);
        history.hits.extend(t.hits);
        history.hosts.extend(t.hosts);
        history.skipped_lines += t.skipped_lines;
    }
    let rules = scan_codex_rules_file(&home_dir.join(".codex/rules/default.rules"), since);
    ExtraScan { history, rules }
}

fn rules_source_label(rules_hits: &[Hit]) -> &'static str {
    let has_codex = rules_hits.iter().any(|h| h.agent == "Codex");
    let has_claude = rules_hits.iter().any(|h| h.agent == "Claude Code");
    match (has_codex, has_claude) {
        (true, true) => "~/.codex/rules/default.rules & .claude/settings.local.json",
        (false, true) => ".claude/settings.local.json",
        _ => "~/.codex/rules/default.rules",
    }
}

fn format_since_last_zero_new_risks_line(prev_short: &str, has_current_rules: bool) -> String {
    if has_current_rules {
        format!("  !  No new risks in logs since your last check ({prev_short} UTC), but ~/.codex/rules/default.rules changed — review below:")
    } else {
        format!("  ✓  No new risks since your last check ({prev_short} UTC).")
    }
}

fn format_since_last_zero_new_risks_line_for_hits(prev_short: &str, rules_hits: &[Hit]) -> String {
    if rules_hits.is_empty() {
        return format_since_last_zero_new_risks_line(prev_short, false);
    }
    let has_codex = rules_hits.iter().any(|h| h.agent == "Codex");
    let has_claude = rules_hits.iter().any(|h| h.agent == "Claude Code");
    match (has_codex, has_claude) {
        (true, true) => format!(
            "  !  No new risks in logs since your last check ({prev_short} UTC), but ~/.codex/rules/default.rules & .claude/settings.local.json have findings — review below:"
        ),
        (false, true) => format!(
            "  !  No new risks in logs since your last check ({prev_short} UTC), but active .claude/settings.local.json has findings — review below:"
        ),
        _ => format_since_last_zero_new_risks_line(prev_short, true),
    }
}

fn format_current_rules_section(rules_hits: &[Hit]) -> String {
    if rules_hits.is_empty() {
        return String::new();
    }
    let source = rules_source_label(rules_hits);
    let mut out = format!(
        "\n  Findings in {source} ({}, separate from agent action counts):\n",
        rules_hits.len()
    );
    for e in rules_hits.iter().take(EXAMPLES) {
        out.push_str(&format!("    {}  {:<11}  {}\n", e.ts, e.agent, e.text));
    }
    out
}

fn thousands(x: usize) -> String {
    let s = x.to_string();
    let mut o = String::new();
    for (i, c) in s.chars().enumerate() {
        if i > 0 && (s.len() - i) % 3 == 0 {
            o.push(',');
        }
        o.push(c);
    }
    o
}

const PROGRESS_INTERVAL_MS: u64 = 250;
const NON_TTY_PROGRESS_INTERVAL_MS: u64 = 2_000;

fn progress_interval_ms(is_tty: bool) -> u64 {
    if is_tty { PROGRESS_INTERVAL_MS } else { NON_TTY_PROGRESS_INTERVAL_MS }
}

fn should_show_progress(json: bool, share: bool, file_count: usize) -> bool {
    !json && !share && file_count > 0
}

fn format_eta(done: usize, total: usize, elapsed_ms: u64) -> Option<String> {
    if done == 0 || done >= total || elapsed_ms == 0 {
        return None;
    }
    let remaining_files = (total - done) as u128;
    let remaining_ms = (elapsed_ms as u128 * remaining_files + (done as u128 / 2)) / (done as u128);
    let remaining_secs = ((remaining_ms + 500) / 1000).max(1) as u64;
    if remaining_secs < 60 {
        Some(format!("~{remaining_secs}s left"))
    } else {
        let mins = remaining_secs / 60;
        let secs = remaining_secs % 60;
        if secs == 0 {
            Some(format!("~{mins}m left"))
        } else {
            Some(format!("~{mins}m {secs}s left"))
        }
    }
}

fn format_scan_progress(done: usize, total: usize, bytes: u64, elapsed_ms: u64) -> String {
    let clamped = done.min(total);
    let pct = if total == 0 {
        0
    } else if clamped >= total {
        100
    } else {
        ((clamped.saturating_mul(100) + total / 2) / total).min(99)
    };
    match format_eta(clamped, total, elapsed_ms) {
        Some(eta) => format!(
            "Scanning {pct}% · {eta} · {}/{} session logs ({:.1} GB)…",
            thousands(clamped),
            thousands(total),
            bytes as f64 / 1e9
        ),
        None => format!(
            "Scanning {pct}% · {}/{} session logs ({:.1} GB)…",
            thousands(clamped),
            thousands(total),
            bytes as f64 / 1e9
        ),
    }
}

struct ScanProgressState {
    remaining_chunks: Vec<usize>,
    done: usize,
    last_emitted_done: usize,
    last_emit_ms: u64,
}

struct ScanProgress {
    total: usize,
    bytes: u64,
    enabled: bool,
    interval_ms: u64,
    state: Mutex<ScanProgressState>,
}

impl ScanProgress {
    fn new(chunk_counts: Vec<usize>, bytes: u64, enabled: bool, interval_ms: u64) -> Self {
        let total = chunk_counts.len();
        Self {
            total,
            bytes,
            enabled,
            interval_ms,
            state: Mutex::new(ScanProgressState {
                remaining_chunks: chunk_counts,
                done: 0,
                last_emitted_done: 0,
                last_emit_ms: 0,
            }),
        }
    }

    fn emit_initial_with<F: FnMut(&str, bool)>(&self, mut emit: F) {
        if !self.enabled || self.total == 0 {
            return;
        }
        let _guard = self.state.lock().unwrap_or_else(|e| e.into_inner());
        let line = format_scan_progress(0, self.total, self.bytes, 0);
        emit(&line, false);
    }

    fn record_chunk_done_with<F: FnMut(&str, bool)>(&self, file_idx: usize, elapsed_ms: u64, mut emit: F) -> Option<(String, bool)> {
        let mut state = self.state.lock().unwrap_or_else(|e| e.into_inner());
        let rem = state.remaining_chunks.get_mut(file_idx)?;
        if *rem == 0 {
            return None;
        }
        *rem -= 1;
        if *rem > 0 {
            return None;
        }
        state.done += 1;
        if !self.enabled || self.total == 0 {
            return None;
        }
        let clamped = state.done.min(self.total);
        let is_final = clamped == self.total;
        if !is_final && elapsed_ms.saturating_sub(state.last_emit_ms) < self.interval_ms {
            return None;
        }
        if clamped <= state.last_emitted_done {
            return None;
        }
        state.last_emit_ms = elapsed_ms;
        state.last_emitted_done = clamped;
        let line = format_scan_progress(clamped, self.total, self.bytes, elapsed_ms);
        emit(&line, is_final);
        Some((line, is_final))
    }

    #[cfg(test)]
    fn record_chunk_done(&self, file_idx: usize, elapsed_ms: u64) -> Option<(String, bool)> {
        self.record_chunk_done_with(file_idx, elapsed_ms, |_, _| {})
    }
}

fn write_progress_line_to<W: Write>(w: &mut W, line: &str, is_tty: bool, is_final: bool) {
    if is_tty {
        if is_final {
            let _ = write!(w, "\r\x1b[2K");
        } else {
            let _ = write!(w, "\r\x1b[2K{line}");
        }
        let _ = w.flush();
    } else {
        let _ = writeln!(w, "{line}");
    }
}

fn write_progress_line(line: &str, is_tty: bool, is_final: bool) {
    let stderr = std::io::stderr();
    let mut lock = stderr.lock();
    write_progress_line_to(&mut lock, line, is_tty, is_final);
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct State {
    ts: u64,
    iso: String,
    counts: [usize; 4],
    check_days: Vec<String>,
}

fn format_utc_iso(secs: u64) -> String {
    let days = (secs / 86_400) as i64;
    let rem = secs % 86_400;
    let (h, m, s) = (rem / 3_600, (rem % 3_600) / 60, rem % 60);
    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = (z - era * 146_097) as u64;
    let yoe = (doe - doe / 1_460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe as i64 + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let mo = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if mo <= 2 { y + 1 } else { y };
    format!("{y:04}-{mo:02}-{d:02}T{h:02}:{m:02}:{s:02}Z")
}

fn format_ago(delta_secs: u64) -> String {
    if delta_secs < 60 {
        format!("{delta_secs}s ago")
    } else if delta_secs < 3_600 {
        format!("{}m ago", delta_secs / 60)
    } else if delta_secs < 86_400 {
        format!("{}h ago", delta_secs / 3_600)
    } else {
        format!("{}d ago", delta_secs / 86_400)
    }
}

fn state_path_with(home_dir: &str, xdg_state: Option<&str>) -> Option<PathBuf> {
    if let Some(xdg) = xdg_state.filter(|s| !s.is_empty()) {
        Some(PathBuf::from(xdg).join("ward").join("last-audit.json"))
    } else if !home_dir.is_empty() {
        Some(PathBuf::from(home_dir).join(".local/state/ward/last-audit.json"))
    } else {
        None
    }
}

fn state_path() -> Option<PathBuf> {
    let xdg = std::env::var("XDG_STATE_HOME").ok();
    state_path_with(&home(), xdg.as_deref())
}

fn display_path(p: &Path) -> String {
    let h = home();
    let s = p.display().to_string();
    if !h.is_empty() { s.replace(&h, "~") } else { s }
}

fn merge_check_days(prev: &[String], now_secs: u64) -> Vec<String> {
    let cutoff_day = day(&format_utc_iso(now_secs.saturating_sub(6 * 86_400)));
    let today = day(&format_utc_iso(now_secs));
    let mut days: BTreeSet<String> = prev
        .iter()
        .filter(|d| d.as_str() >= cutoff_day.as_str() && d.as_str() <= today.as_str())
        .cloned()
        .collect();
    days.insert(today);
    days.into_iter().collect()
}

fn load_state(path: &Path) -> Option<State> {
    let text = std::fs::read_to_string(path).ok()?;
    let v: Value = serde_json::from_str(&text).ok()?;
    let ts = v["ts"].as_u64()?;
    let iso = v["iso"].as_str().map(String::from).unwrap_or_else(|| format_utc_iso(ts));
    let mut counts = [0usize; 4];
    for (i, k) in Kind::ALL.iter().enumerate() {
        counts[i] = v["counts"][k.key()].as_u64().unwrap_or(0) as usize;
    }
    let check_days = v["check_days"]
        .as_array()
        .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
        .unwrap_or_default();
    Some(State { ts, iso, counts, check_days })
}

const MAX_FUTURE_CHECKPOINT_SECS: u64 = 5 * 60;

#[derive(Clone, Debug, PartialEq, Eq)]
struct ResolvedCheckpoint {
    prev: Option<State>,
    check_days: Vec<String>,
    ignored_future_iso: Option<String>,
}

fn resolve_checkpoint(loaded: Option<State>, now_secs: u64) -> ResolvedCheckpoint {
    let Some(mut state) = loaded else {
        return ResolvedCheckpoint { prev: None, check_days: Vec::new(), ignored_future_iso: None };
    };
    let today = day(&format_utc_iso(now_secs));
    state.check_days.retain(|d| d.as_str() <= today.as_str());
    if state.ts.saturating_sub(now_secs) > MAX_FUTURE_CHECKPOINT_SECS {
        let ignored_iso = format_utc_iso(state.ts);
        return ResolvedCheckpoint {
            prev: None,
            check_days: state.check_days,
            ignored_future_iso: Some(ignored_iso),
        };
    }
    if state.ts > now_secs {
        state.ts = now_secs;
        state.iso = format_utc_iso(now_secs);
    }
    let check_days = state.check_days.clone();
    ResolvedCheckpoint { prev: Some(state), check_days, ignored_future_iso: None }
}

fn future_checkpoint_notice(ignored_iso: Option<&str>) -> Option<String> {
    let iso = ignored_iso?;
    let shown = iso.replace('T', " ");
    let shown = shown.trim_end_matches('Z');
    Some(format!("Last checkpoint ({shown} UTC) was ahead of the clock and was not used."))
}

#[cfg(test)]
mod checkpoint_clock_tests {
    use super::*;

    fn iso_secs(s: &str) -> u64 {
        parse_iso_utc(s).unwrap().0 as u64
    }

    #[test]
    fn far_ahead_checkpoint_is_ignored_and_replaced() {
        let now_secs = iso_secs("2026-12-23T12:00:00Z");
        let far_secs = now_secs + 7_200; // 2 hours ahead

        static SEQ: AtomicU64 = AtomicU64::new(0);
        let dir = std::env::temp_dir().join(format!(
            "ward-clock-far-{}-{}",
            std::process::id(),
            SEQ.fetch_add(1, Ordering::Relaxed)
        ));
        let state_file = dir.join("last-audit.json");
        let future_state = State {
            ts: far_secs,
            iso: format_utc_iso(far_secs),
            counts: [1, 0, 2, 0],
            check_days: vec!["2026-12-21".into(), "2026-12-22".into(), "2026-12-25".into()],
        };
        save_state(&state_file, &future_state, 3, 1).unwrap();

        let loaded = load_state(&state_file);
        let resolved = resolve_checkpoint(loaded, now_secs);
        assert_eq!(resolved.prev, None);
        assert_eq!(resolved.check_days, vec!["2026-12-21", "2026-12-22"]);
        assert_eq!(resolved.ignored_future_iso.as_deref(), Some("2026-12-23T14:00:00Z"));

        // Behaves as the first --since-last run using --days.
        let (since, since_iso) = window_since(now_secs, 30, resolved.prev.as_ref());
        assert_eq!(since, UNIX_EPOCH + Duration::from_secs(now_secs - 30 * 86_400));
        assert_eq!(since_iso, "2026-11-23T12:00:00Z");

        // Normal output notice is a single line stating the checkpoint was ahead of the clock and not used.
        let note = future_checkpoint_notice(resolved.ignored_future_iso.as_deref()).expect("expected notice");
        assert!(!note.contains('\n') && !note.contains('\r'), "notice must be one line: {note:?}");
        assert!(note.contains("2026-12-23 14:00:00 UTC"), "missing timestamp: {note}");
        assert!(note.contains("ahead of the clock"), "missing clock wording: {note}");
        assert!(note.contains("not used"), "missing unused wording: {note}");

        // Merged check_days preserves valid past days, drops future ones, and adds today; new checkpoint saves now.
        let merged = merge_check_days(&resolved.check_days, now_secs);
        assert_eq!(merged, vec!["2026-12-21", "2026-12-22", "2026-12-23"]);
        let next = State {
            ts: now_secs,
            iso: format_utc_iso(now_secs),
            counts: [0; 4],
            check_days: merged.clone(),
        };
        save_state(&state_file, &next, 1, 0).unwrap();
        let reloaded = load_state(&state_file).unwrap();
        std::fs::remove_dir_all(&dir).ok();
        assert_eq!(reloaded.ts, now_secs);
        assert_eq!(reloaded.iso, "2026-12-23T12:00:00Z");
        assert_eq!(reloaded.check_days, vec!["2026-12-21", "2026-12-22", "2026-12-23"]);

        // Just past the 5-minute boundary (301s ahead) is also rejected.
        let just_over = State {
            ts: now_secs + 301,
            iso: format_utc_iso(now_secs + 301),
            counts: [0; 4],
            check_days: vec!["2026-12-22".into()],
        };
        let over_res = resolve_checkpoint(Some(just_over), now_secs);
        assert_eq!(over_res.prev, None);
        assert_eq!(over_res.check_days, vec!["2026-12-22"]);
        assert_eq!(over_res.ignored_future_iso.as_deref(), Some("2026-12-23T12:05:01Z"));
    }

    #[test]
    fn slightly_ahead_checkpoint_is_treated_as_now() {
        let now_secs = iso_secs("2026-12-23T23:58:00Z");

        // 1 minute ahead and exactly 5 minutes ahead (crossing UTC midnight into 2026-12-24).
        for skew in [60u64, 300u64] {
            let ahead_secs = now_secs + skew;
            let st = State {
                ts: ahead_secs,
                iso: format_utc_iso(ahead_secs),
                counts: [2, 1, 0, 3],
                check_days: vec!["2026-12-22".into(), "2026-12-23".into(), "2026-12-24".into()],
            };
            let resolved = resolve_checkpoint(Some(st), now_secs);
            assert_eq!(resolved.ignored_future_iso, None, "skew={skew}");
            assert_eq!(future_checkpoint_notice(resolved.ignored_future_iso.as_deref()), None);

            let prev = resolved.prev.as_ref().expect("slightly ahead checkpoint should be kept");
            assert_eq!(prev.ts, now_secs, "skew={skew}");
            assert_eq!(prev.iso, "2026-12-23T23:58:00Z", "skew={skew}");
            assert_eq!(prev.counts, [2, 1, 0, 3]);
            assert_eq!(prev.check_days, vec!["2026-12-22", "2026-12-23"]);
            assert_eq!(resolved.check_days, vec!["2026-12-22", "2026-12-23"]);

            let (since, since_iso) = window_since(now_secs, 30, resolved.prev.as_ref());
            assert_eq!(since, UNIX_EPOCH + Duration::from_secs(now_secs));
            assert_eq!(since_iso, "2026-12-23T23:58:00Z");
        }
    }

    #[test]
    fn past_checkpoint_is_used_as_is() {
        let now_secs = iso_secs("2026-12-23T12:00:00Z");
        let past_secs = now_secs - 3_600;
        let st = State {
            ts: past_secs,
            iso: format_utc_iso(past_secs),
            counts: [1, 2, 3, 4],
            check_days: vec!["2026-12-22".into(), "2026-12-23".into()],
        };
        let resolved = resolve_checkpoint(Some(st.clone()), now_secs);
        assert_eq!(resolved.prev, Some(st));
        assert_eq!(resolved.check_days, vec!["2026-12-22", "2026-12-23"]);
        assert_eq!(resolved.ignored_future_iso, None);
        assert_eq!(future_checkpoint_notice(resolved.ignored_future_iso.as_deref()), None);

        let (since, since_iso) = window_since(now_secs, 30, resolved.prev.as_ref());
        assert_eq!(since, UNIX_EPOCH + Duration::from_secs(past_secs));
        assert_eq!(since_iso, "2026-12-23T11:00:00Z");

        // Exact current second and missing checkpoint also produce no notice.
        let exact = State {
            ts: now_secs,
            iso: format_utc_iso(now_secs),
            counts: [0; 4],
            check_days: vec!["2026-12-23".into()],
        };
        let exact_res = resolve_checkpoint(Some(exact.clone()), now_secs);
        assert_eq!(exact_res.prev, Some(exact));
        assert_eq!(exact_res.ignored_future_iso, None);

        let none_res = resolve_checkpoint(None, now_secs);
        assert_eq!(none_res.prev, None);
        assert!(none_res.check_days.is_empty());
        assert_eq!(none_res.ignored_future_iso, None);
    }

    #[test]
    fn future_days_in_check_days_are_dropped() {
        let now_secs = iso_secs("2026-12-23T12:00:00Z");
        let raw_days: Vec<String> = vec![
            "2026-12-10".into(), // older than 7d window
            "2026-12-17".into(), // oldest kept day in 7d window
            "2026-12-22".into(), // yesterday
            "2026-12-24".into(), // tomorrow (future)
            "2027-05-01".into(), // far future
        ];

        // merge_check_days itself filters out future days and too-old days.
        assert_eq!(
            merge_check_days(&raw_days, now_secs),
            vec!["2026-12-17", "2026-12-22", "2026-12-23"]
        );

        // Past checkpoint with stray future check_days strips them.
        let past_with_future_days = State {
            ts: now_secs - 600,
            iso: format_utc_iso(now_secs - 600),
            counts: [0; 4],
            check_days: raw_days.clone(),
        };
        let past_res = resolve_checkpoint(Some(past_with_future_days), now_secs);
        assert_eq!(past_res.check_days, vec!["2026-12-10", "2026-12-17", "2026-12-22"]);
        assert_eq!(
            merge_check_days(&past_res.check_days, now_secs),
            vec!["2026-12-17", "2026-12-22", "2026-12-23"]
        );

        // Far-ahead checkpoint drops future days while preserving non-future days for the 7d streak.
        let far_with_future_days = State {
            ts: now_secs + 86_400,
            iso: format_utc_iso(now_secs + 86_400),
            counts: [0; 4],
            check_days: raw_days,
        };
        let far_res = resolve_checkpoint(Some(far_with_future_days), now_secs);
        assert_eq!(far_res.prev, None);
        assert_eq!(far_res.check_days, vec!["2026-12-10", "2026-12-17", "2026-12-22"]);
        assert_eq!(
            merge_check_days(&far_res.check_days, now_secs),
            vec!["2026-12-17", "2026-12-22", "2026-12-23"]
        );
    }
}

struct TempFileGuard {
    path: Option<PathBuf>,
}

impl TempFileGuard {
    fn new(path: PathBuf) -> Self {
        Self { path: Some(path) }
    }

    fn disarm(&mut self) {
        self.path = None;
    }
}

impl Drop for TempFileGuard {
    fn drop(&mut self) {
        if let Some(path) = &self.path {
            let _ = std::fs::remove_file(path);
        }
    }
}

fn resolve_state_target(path: &Path) -> std::io::Result<PathBuf> {
    const MAX_SYMLINKS: usize = 40;
    let mut cur = path.to_path_buf();
    for _ in 0..MAX_SYMLINKS {
        match std::fs::symlink_metadata(&cur) {
            Ok(meta) if meta.file_type().is_symlink() => {
                let link = std::fs::read_link(&cur)?;
                cur = if link.is_absolute() {
                    link
                } else {
                    match cur.parent() {
                        Some(parent) if !parent.as_os_str().is_empty() => parent.join(link),
                        _ => link,
                    }
                };
            }
            Ok(_) => return Ok(cur),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(cur),
            Err(e) => return Err(e),
        }
    }
    Err(std::io::Error::new(
        std::io::ErrorKind::InvalidInput,
        "too many levels of symbolic links",
    ))
}

fn create_temp_state_file(parent: &Path, target: &Path) -> std::io::Result<(File, PathBuf)> {
    static SEQ: AtomicU64 = AtomicU64::new(0);
    let base = target
        .file_name()
        .and_then(|n| n.to_str())
        .filter(|n| !n.is_empty() && *n != "." && *n != "..")
        .unwrap_or("last-audit.json");
    let pid = std::process::id();
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    for _ in 0..64 {
        let seq = SEQ.fetch_add(1, Ordering::Relaxed);
        let tmp_path = parent.join(format!(".{base}.tmp.{pid}.{seq}.{nanos}"));
        let mut opts = OpenOptions::new();
        opts.write(true).create_new(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            opts.mode(0o600);
        }
        match opts.open(&tmp_path) {
            Ok(file) => return Ok((file, tmp_path)),
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(e),
        }
    }
    Err(std::io::Error::new(
        std::io::ErrorKind::AlreadyExists,
        "could not create unique temporary state file",
    ))
}

fn atomic_write_private_with<F>(path: &Path, write_fn: F) -> std::io::Result<()>
where
    F: FnOnce(&mut File) -> std::io::Result<()>,
{
    let target = resolve_state_target(path)?;
    let parent = match target.parent() {
        Some(p) if !p.as_os_str().is_empty() => {
            std::fs::create_dir_all(p)?;
            p
        }
        _ => Path::new("."),
    };
    let (file, tmp_path) = create_temp_state_file(parent, &target)?;
    let mut guard = TempFileGuard::new(tmp_path.clone());
    {
        let mut file = file;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            file.set_permissions(std::fs::Permissions::from_mode(0o600))?;
        }
        write_fn(&mut file)?;
        file.flush()?;
        file.sync_all()?;
    }
    std::fs::rename(&tmp_path, &target)?;
    guard.disarm();
    if let Ok(dir) = File::open(parent) {
        let _ = dir.sync_all();
    }
    Ok(())
}

fn save_state(path: &Path, state: &State, sessions: usize, hosts: usize) -> std::io::Result<()> {
    let mut counts = serde_json::Map::new();
    for (i, k) in Kind::ALL.iter().enumerate() {
        counts.insert(k.key().into(), state.counts[i].into());
    }
    let body = serde_json::json!({
        "version": VERSION,
        "ts": state.ts,
        "iso": state.iso,
        "sessions": sessions,
        "counts": counts,
        "hosts": hosts,
        "check_days": state.check_days,
    });
    let payload = format!("{body}\n");
    atomic_write_private_with(path, |file| file.write_all(payload.as_bytes()))
}

fn one_line_reason(err: &std::io::Error) -> String {
    err.to_string().split_whitespace().collect::<Vec<_>>().join(" ")
}

fn checkpoint_status_line(path: &Path, is_first_run: bool, checked_days: usize, save_result: &std::io::Result<()>) -> String {
    let shown = display_path(path);
    match save_result {
        Ok(()) if is_first_run => format!("Local-only. First --since-last run — baseline saved to {shown}."),
        Ok(()) => format!("Local-only. Updated checkpoint in {shown} (checked {checked_days}/7 days)."),
        Err(err) if is_first_run => format!(
            "Local-only. First --since-last run — could not save baseline checkpoint to {shown}: {}.",
            one_line_reason(err)
        ),
        Err(err) => format!("Local-only. Could not save checkpoint to {shown}: {}.", one_line_reason(err)),
    }
}

fn checkpoint_empty_baseline_line(path: &Path, save_result: &std::io::Result<()>) -> String {
    let shown = display_path(path);
    match save_result {
        Ok(()) => format!("Saved baseline checkpoint in {shown}."),
        Err(err) => format!("Could not save baseline checkpoint to {shown}: {}.", one_line_reason(err)),
    }
}

fn checkpoint_save_warning(path: &Path, save_result: &std::io::Result<()>) -> Option<String> {
    let Err(err) = save_result else { return None };
    Some(format!(
        "ward: warning: could not save checkpoint to {}: {}",
        display_path(path),
        one_line_reason(err)
    ))
}

fn build_audit_json(
    days: u64,
    sessions: usize,
    actions: [usize; 2],
    count_arr: [usize; 4],
    hosts: usize,
    rules_findings: usize,
    skipped_lines: usize,
) -> Value {
    let mut counts = serde_json::Map::new();
    for (k, c) in Kind::ALL.into_iter().zip(count_arr) {
        counts.insert(k.key().into(), c.into());
    }
    serde_json::json!({
        "version": VERSION,
        "days": days,
        "sessions": sessions,
        "actions": {"claude_code": actions[0], "codex": actions[1]},
        "counts": counts,
        "hosts": hosts,
        "rules_findings": rules_findings,
        "skipped_lines": skipped_lines,
    })
}

fn add_since_last_json_fields(
    out: &mut Value,
    prev_iso: Option<&str>,
    checked_at: &str,
    new_risks: usize,
    days_checked_7d: usize,
    checkpoint_saved: bool,
) {
    if let Some(obj) = out.as_object_mut() {
        obj.insert("since_last".into(), true.into());
        obj.insert("previous_check".into(), prev_iso.map(|s| Value::String(s.to_string())).unwrap_or(Value::Null));
        obj.insert("checked_at".into(), checked_at.into());
        obj.insert("new_risks".into(), new_risks.into());
        obj.insert("days_checked_7d".into(), days_checked_7d.into());
        obj.insert("checkpoint_saved".into(), checkpoint_saved.into());
    }
}

#[cfg(test)]
mod checkpoint_message_tests {
    use super::*;

    #[test]
    fn first_run_saved_and_not_saved() {
        let p = PathBuf::from(home()).join(".local/state/ward/last-audit.json");
        let shown = display_path(&p);
        if !home().is_empty() {
            assert_eq!(shown, "~/.local/state/ward/last-audit.json");
        }

        let saved = checkpoint_status_line(&p, true, 1, &Ok(()));
        assert_eq!(saved, format!("Local-only. First --since-last run — baseline saved to {shown}."));

        let err = std::io::Error::new(std::io::ErrorKind::PermissionDenied, "permission denied");
        let failed = checkpoint_status_line(&p, true, 1, &Err(err));
        assert!(failed.contains(&shown), "missing display_path: {failed}");
        assert!(failed.contains("permission denied"), "missing reason: {failed}");
        assert!(failed.to_ascii_lowercase().contains("could not save"), "missing failure wording: {failed}");
        assert!(!failed.contains("baseline saved"), "must not claim saved: {failed}");

        let empty_saved = checkpoint_empty_baseline_line(&p, &Ok(()));
        assert_eq!(empty_saved, format!("Saved baseline checkpoint in {shown}."));

        let err_full = std::io::Error::new(std::io::ErrorKind::StorageFull, "no space left on device");
        let empty_failed = checkpoint_empty_baseline_line(&p, &Err(err_full));
        assert!(empty_failed.contains(&shown), "missing display_path: {empty_failed}");
        assert!(empty_failed.contains("no space left on device"), "missing reason: {empty_failed}");
        assert!(empty_failed.to_ascii_lowercase().contains("could not save"), "missing failure wording: {empty_failed}");
        assert!(!empty_failed.contains("Saved baseline"), "must not claim saved: {empty_failed}");
    }

    #[test]
    fn later_run_saved_and_not_saved() {
        let p = PathBuf::from(home()).join(".local/state/ward/last-audit.json");
        let shown = display_path(&p);

        let saved = checkpoint_status_line(&p, false, 4, &Ok(()));
        assert_eq!(saved, format!("Local-only. Updated checkpoint in {shown} (checked 4/7 days)."));

        let err = std::io::Error::new(std::io::ErrorKind::ReadOnlyFilesystem, "read-only file system");
        let failed = checkpoint_status_line(&p, false, 4, &Err(err));
        assert!(failed.contains(&shown), "missing display_path: {failed}");
        assert!(failed.contains("read-only file system"), "missing reason: {failed}");
        assert!(failed.to_ascii_lowercase().contains("could not save"), "missing failure wording: {failed}");
        assert!(!failed.contains("Updated checkpoint"), "must not claim updated: {failed}");
    }

    #[test]
    fn stderr_warning_for_json_and_share() {
        let p = PathBuf::from(home()).join(".local/state/ward/last-audit.json");
        let shown = display_path(&p);

        assert_eq!(checkpoint_save_warning(&p, &Ok(())), None);

        let err = std::io::Error::new(std::io::ErrorKind::PermissionDenied, "permission denied\nfolder read-only");
        let warn = checkpoint_save_warning(&p, &Err(err)).expect("expected warning on failure");
        assert!(!warn.contains('\n') && !warn.contains('\r'), "warning must be one line: {warn:?}");
        assert!(warn.contains(&shown), "warning missing display_path: {warn}");
        assert!(warn.contains("permission denied folder read-only"), "warning missing reason: {warn}");
        assert!(warn.to_ascii_lowercase().contains("could not save"), "warning missing failure wording: {warn}");
    }

    #[test]
    fn json_checkpoint_saved_flag_for_first_and_later_runs() {
        let base = serde_json::json!({"version": VERSION, "days": 30, "sessions": 1});
        assert!(base.get("checkpoint_saved").is_none());

        let mut first_saved = base.clone();
        add_since_last_json_fields(&mut first_saved, None, "2026-12-23T00:00:00Z", 2, 1, true);
        assert_eq!(first_saved["previous_check"], Value::Null);
        assert_eq!(first_saved["checkpoint_saved"], Value::Bool(true));

        let mut first_failed = base.clone();
        add_since_last_json_fields(&mut first_failed, None, "2026-12-23T00:00:00Z", 2, 1, false);
        assert_eq!(first_failed["previous_check"], Value::Null);
        assert_eq!(first_failed["checkpoint_saved"], Value::Bool(false));

        let mut later_saved = base.clone();
        add_since_last_json_fields(&mut later_saved, Some("2026-12-22T00:00:00Z"), "2026-12-23T00:00:00Z", 0, 2, true);
        assert_eq!(later_saved["previous_check"], Value::String("2026-12-22T00:00:00Z".into()));
        assert_eq!(later_saved["checkpoint_saved"], Value::Bool(true));

        let mut later_failed = base;
        add_since_last_json_fields(&mut later_failed, Some("2026-12-22T00:00:00Z"), "2026-12-23T00:00:00Z", 0, 2, false);
        assert_eq!(later_failed["previous_check"], Value::String("2026-12-22T00:00:00Z".into()));
        assert_eq!(later_failed["checkpoint_saved"], Value::Bool(false));
    }
}

fn format_share_summary_with_rules(
    days: u64,
    since_last: bool,
    sessions: usize,
    actions: usize,
    counts: [usize; 4],
    hosts: usize,
    days_checked_7d: Option<usize>,
    rules_findings: usize,
) -> String {
    let n = thousands;
    let scope = if since_last { "since last check".to_string() } else { format!("last {days} days") };
    let status_line = match days_checked_7d {
        Some(checked) => format!("Read-only local scan · checked {checked}/7 days · no paths or secrets included"),
        None => "Read-only local scan · no paths or secrets included".to_string(),
    };
    let rules_suffix = if rules_findings > 0 {
        let word = if rules_findings == 1 { "finding" } else { "findings" };
        format!(" · {} approval-rule {word}", n(rules_findings))
    } else {
        String::new()
    };
    format!(
        "ward audit ({scope}) · {} sessions · {} agent actions\n  {} secret-file hits · {} live-looking secrets sent to model\n  {} destructive commands · {} network commands ({}){rules_suffix}\n  {status_line}\n  Install: {REPO}",
        n(sessions),
        n(actions),
        n(counts[0]),
        n(counts[1]),
        n(counts[2]),
        n(counts[3]),
        host_count(hosts),
    )
}

#[cfg(test)]
fn format_share_summary(days: u64, since_last: bool, sessions: usize, actions: usize, counts: [usize; 4], hosts: usize, days_checked_7d: Option<usize>) -> String {
    format_share_summary_with_rules(days, since_last, sessions, actions, counts, hosts, days_checked_7d, 0)
}

fn host_count(hosts: usize) -> String {
    format!("{} host{}", thousands(hosts), if hosts == 1 { "" } else { "s" })
}

fn format_share_markdown_with_rules(
    days: u64,
    since_last: bool,
    sessions: usize,
    actions: usize,
    counts: [usize; 4],
    hosts: usize,
    days_checked_7d: Option<usize>,
    rules_findings: usize,
) -> String {
    let n = thousands;
    let scope = if since_last { "since last check".to_string() } else { format!("last {days} days") };
    let heading = match days_checked_7d {
        Some(checked) => format!("### ward audit ({scope} · checked {checked}/7 days)"),
        None => format!("### ward audit ({scope})"),
    };
    let rules_row = if rules_findings > 0 {
        format!("\n| Approval-rule findings | {} |", n(rules_findings))
    } else {
        String::new()
    };
    format!(
        "{heading}\n\n| Metric | Count |\n| --- | ---: |\n| Sessions scanned | {} |\n| Agent actions | {} |\n| Secret-file hits | {} |\n| Live-looking secrets sent to model | {} |\n| Destructive commands | {} |\n| Network commands | {} ({}) |{rules_row}\n\nRead-only local scan — no paths, hostnames, or raw secrets included. Install: [whereisdw/ward]({REPO})",
        n(sessions),
        n(actions),
        n(counts[0]),
        n(counts[1]),
        n(counts[2]),
        n(counts[3]),
        host_count(hosts),
    )
}

#[cfg(test)]
fn format_share_markdown(days: u64, since_last: bool, sessions: usize, actions: usize, counts: [usize; 4], hosts: usize, days_checked_7d: Option<usize>) -> String {
    format_share_markdown_with_rules(days, since_last, sessions, actions, counts, hosts, days_checked_7d, 0)
}

const DEFAULT_DAYS: u64 = 7;
const WIDER_HISTORY_DAYS: u64 = 30;
const USAGE: &str = "Usage: ward audit [--days N] [--since-last] [--share [--markdown]] [--json] [--no-promo]";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct AuditOpts {
    days: u64,
    json: bool,
    share: bool,
    markdown: bool,
    since_last: bool,
    no_promo: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Command {
    Version,
    Help,
    Audit(AuditOpts),
}

fn parse_args<S: AsRef<str>>(args: &[S]) -> Result<Command, String> {
    let args: Vec<&str> = args.iter().map(AsRef::as_ref).collect();
    let pre_comment = match args.iter().position(|&a| a == "#") {
        Some(pos) => &args[..pos],
        None => &args[..],
    };
    if pre_comment.iter().any(|&a| a == "--version" || a == "-V") {
        return Ok(Command::Version);
    }
    if pre_comment.iter().any(|&a| a == "--help" || a == "-h") {
        return Ok(Command::Help);
    }
    if let Some(&first) = pre_comment.first() {
        if first != "audit" && !first.starts_with('-') {
            return Err(format!("ward: unknown command '{}'. {USAGE}", first.escape_debug()));
        }
    }
    let mut opts = AuditOpts { days: DEFAULT_DAYS, json: false, share: false, markdown: false, since_last: false, no_promo: false };
    let mut seen_audit = false;
    let mut i = 0;
    while i < args.len() {
        let arg = args[i];
        match arg {
            "#" => break,
            "audit" if !seen_audit => seen_audit = true,
            "--json" => opts.json = true,
            "--share" => opts.share = true,
            "--markdown" => opts.markdown = true,
            "--since-last" => opts.since_last = true,
            "--no-promo" => opts.no_promo = true,
            _ if arg == "--days" || arg.starts_with("--days=") => {
                let val = if let Some(v) = arg.strip_prefix("--days=") {
                    if v.is_empty() {
                        return Err(format!("ward: missing value for --days. {USAGE}"));
                    }
                    v
                } else {
                    i += 1;
                    let Some(&v) = args.get(i) else {
                        return Err(format!("ward: missing value for --days. {USAGE}"));
                    };
                    v
                };
                opts.days = Some(val)
                    .filter(|v| v.bytes().all(|b| b.is_ascii_digit()))
                    .and_then(|v| v.parse::<u64>().ok())
                    .filter(|&n| n > 0)
                    .ok_or_else(|| format!("ward: invalid value '{}' for --days. {USAGE}", val.escape_debug()))?;
            }
            _ if arg.starts_with('-') => return Err(format!("ward: unknown option '{}'. {USAGE}", arg.escape_debug())),
            _ => return Err(format!("ward: unexpected argument '{}'. {USAGE}", arg.escape_debug())),
        }
        i += 1;
    }
    Ok(Command::Audit(opts))
}

fn skipped_lines_notice(skipped: usize) -> Option<String> {
    if skipped == 0 {
        return None;
    }
    let noun = if skipped == 1 { "malformed JSONL line" } else { "malformed JSONL lines" };
    Some(format!("Note: skipped {} {noun} while reading session logs.", thousands(skipped)))
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let AuditOpts { days, json, share, markdown, since_last, no_promo } = match parse_args(&args) {
        Ok(Command::Version) => {
            println!("ward {VERSION}");
            return;
        }
        Ok(Command::Help) => {
            println!("ward {VERSION} — see what your AI coding agents did on this Mac\n\n{USAGE}\n\nRead-only by default. Reads ~/.claude/projects, ~/.claude/history.jsonl, per-project .claude/settings.local.json (from session cwd), ~/.codex/sessions, ~/.codex/history.jsonl, and ~/.codex/rules/default.rules. Nothing leaves this machine.\n--since-last shows only new risks since your previous check and saves a local timestamp & counts in ~/.local/state/ward/last-audit.json.\n--share prints a 5-line shareable summary with counts and install URL only (no paths or secrets); add --markdown for a Markdown table.\n--no-promo (or WARD_NO_PROMO=1 / WARD_NO_TIPS=1) hides the interactive Lidnight tip.\n{REPO}");
            return;
        }
        Ok(Command::Audit(opts)) => opts,
        Err(msg) => {
            eprintln!("{msg}");
            std::process::exit(2);
        }
    };
    let now = SystemTime::now();
    let now_secs = now.duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    let now_iso = format_utc_iso(now_secs);
    let spath = if since_last { state_path() } else { None };
    let ResolvedCheckpoint { prev, check_days: prev_check_days, ignored_future_iso } =
        resolve_checkpoint(spath.as_deref().and_then(load_state), now_secs);
    let (since, since_iso_owned) = window_since(now_secs, days, prev.as_ref());
    let since_iso = Some(since_iso_owned.as_str());
    if !json && !share {
        eprintln!("Checking local Claude Code and Codex session logs…");
    }
    let h = PathBuf::from(home());
    let mut files: Vec<(PathBuf, &'static str, u64)> = Vec::new();
    for (dir, agent) in [(h.join(".claude/projects"), "Claude Code"), (h.join(".codex/sessions"), "Codex")] {
        let v = walk_with_sizes(&dir, since);
        files.extend(v.into_iter().map(|(p, len)| (p, agent, len)));
    }
    files.sort_by(|a, b| a.0.cmp(&b.0));
    let chunk_counts: Vec<usize> = files.iter().map(|(_, _, len)| (*len).div_ceil(CHUNK).max(1) as usize).collect();
    let bytes: u64 = files.iter().map(|(_, _, len)| *len).sum();
    let show_progress = should_show_progress(json, share, files.len());
    let is_tty = std::io::stderr().is_terminal();
    let progress = ScanProgress::new(chunk_counts, bytes, show_progress, progress_interval_ms(is_tty));
    progress.emit_initial_with(|line, is_final| write_progress_line(line, is_tty, is_final));
    let started = std::time::Instant::now();
    let mut total = scan_session_files(&files, since_iso, CHUNK, |file_idx| {
        progress.record_chunk_done_with(file_idx, started.elapsed().as_millis() as u64, |line, is_final| {
            write_progress_line(line, is_tty, is_final);
        });
    });
    let extra = scan_extra_files(&h, since, since_iso);
    total.hits.extend(extra.history.hits);
    total.hosts.extend(extra.history.hosts);
    total.skipped_lines += extra.history.skipped_lines;
    // Approval rules in default.rules and project .claude/settings.local.json are not executed agent actions;
    // keep them in a separate section/field.
    let mut rules_hits = extra.rules.hits;
    rules_hits.extend(scan_claude_settings_local_files(&total.claude_cwds, &h).hits);
    rules_hits.sort_by(|a, b| b.ts.cmp(&a.ts));
    let mut hits = total.hits;
    hits.sort_by(|a, b| b.ts.cmp(&a.ts));
    let count = |k: Kind| hits.iter().filter(|h| h.kind == k).count();
    let count_arr = [count(Kind::SecretFile), count(Kind::SecretLeak), count(Kind::Destructive), count(Kind::Network)];
    let new_risks: usize = count_arr.iter().sum();
    let (check_days, save_result) = if since_last {
        let merged = merge_check_days(&prev_check_days, now_secs);
        let next_state = State { ts: now_secs, iso: now_iso.clone(), counts: count_arr, check_days: merged.clone() };
        let res = spath.as_deref().map(|p| save_state(p, &next_state, total.sessions, total.hosts.len()));
        (merged, res)
    } else {
        (Vec::new(), None)
    };
    let checkpoint_saved = matches!(save_result, Some(Ok(())));
    if json {
        let mut out = build_audit_json(
            days,
            total.sessions,
            total.actions,
            count_arr,
            total.hosts.len(),
            rules_hits.len(),
            total.skipped_lines,
        );
        if since_last {
            add_since_last_json_fields(
                &mut out,
                prev.as_ref().map(|p| p.iso.as_str()),
                &now_iso,
                new_risks,
                check_days.len(),
                checkpoint_saved,
            );
        }
        if let Some(warn) = spath
            .as_deref()
            .zip(save_result.as_ref())
            .and_then(|(sp, res)| checkpoint_save_warning(sp, res))
        {
            eprintln!("{warn}");
        }
        println!("{out}");
        return;
    }
    if share {
        let checked_7d = if since_last { Some(check_days.len()) } else { None };
        let out = if markdown {
            format_share_markdown_with_rules(days, since_last && prev.is_some(), total.sessions, total.actions[0] + total.actions[1], count_arr, total.hosts.len(), checked_7d, rules_hits.len())
        } else {
            format_share_summary_with_rules(days, since_last && prev.is_some(), total.sessions, total.actions[0] + total.actions[1], count_arr, total.hosts.len(), checked_7d, rules_hits.len())
        };
        if let Some(warn) = spath
            .as_deref()
            .zip(save_result.as_ref())
            .and_then(|(sp, res)| checkpoint_save_warning(sp, res))
        {
            eprintln!("{warn}");
        }
        println!("{out}");
        return;
    }
    let n = thousands;
    if let Some(p) = &prev {
        let ago = format_ago(now_secs.saturating_sub(p.ts));
        let prev_short = p.iso.replace('T', " ").trim_end_matches('Z').to_string();
        println!(
            "\nward audit --since-last · since {prev_short} UTC ({ago}) · {} sessions · {} agent actions (Claude Code {} · Codex {}) · {:.1}s",
            n(total.sessions),
            n(total.actions[0] + total.actions[1]),
            n(total.actions[0]),
            n(total.actions[1]),
            started.elapsed().as_secs_f32()
        );
        if let Some(note) = skipped_lines_notice(total.skipped_lines) {
            println!("{note}");
        }
        if let (Some(sp), Some(res)) = (&spath, &save_result) {
            println!("{}\n", checkpoint_status_line(sp, false, check_days.len(), res));
        }
        if new_risks == 0 {
            println!("{}", format_since_last_zero_new_risks_line_for_hits(&prev_short, &rules_hits));
            let rules_block = format_current_rules_section(&rules_hits);
            if !rules_block.is_empty() {
                print!("{rules_block}");
            }
            println!();
            emit_lidnight_tip_if_eligible(now_secs, json, share, no_promo);
            return;
        }
    } else {
        if total.sessions == 0 && hits.is_empty() && rules_hits.is_empty() {
            println!("\nward audit · last {days} days · no Claude Code or Codex sessions found");
            println!("Looked in ~/.claude/projects, ~/.claude/history.jsonl, ~/.codex/sessions, ~/.codex/history.jsonl, and ~/.codex/rules/default.rules. Nothing to report yet — not the same as safe.");
            if let Some(note) = skipped_lines_notice(total.skipped_lines) {
                println!("{note}");
            }
            if let Some(note) = future_checkpoint_notice(ignored_future_iso.as_deref()) {
                println!("{note}");
            }
            if let (Some(sp), Some(res)) = (&spath, &save_result) {
                println!("{}", checkpoint_empty_baseline_line(sp, res));
            }
            println!("Older history? Try: ward audit --days 365\n");
            emit_lidnight_tip_if_eligible(now_secs, json, share, no_promo);
            return;
        }
        println!(
            "\nward audit · last {days} days · {} sessions · {} agent actions (Claude Code {} · Codex {}) · {:.1}s",
            n(total.sessions),
            n(total.actions[0] + total.actions[1]),
            n(total.actions[0]),
            n(total.actions[1]),
            started.elapsed().as_secs_f32()
        );
        if let Some(note) = skipped_lines_notice(total.skipped_lines) {
            println!("{note}");
        }
        if let Some(note) = future_checkpoint_notice(ignored_future_iso.as_deref()) {
            println!("{note}");
        }
        if let (Some(sp), Some(res)) = (&spath, &save_result) {
            println!("{}\n", checkpoint_status_line(sp, true, check_days.len(), res));
        } else {
            println!("Read-only. Nothing left this Mac.\n");
        }
    }
    print!("{}", format_audit_body(&hits, total.hosts.len(), &rules_hits, days, prev.is_some()));
    emit_lidnight_tip_if_eligible(now_secs, json, share, no_promo);
}

const LIDNIGHT_BUY_URL: &str = "https://lidnight.app/en/buy/?from=ward-audit";
// 2027-01-16 17:00 KST == 2027-01-16 08:00:00 UTC
const LIDNIGHT_HALF_PRICE_END_UTC_SECS: u64 = 1_800_086_400;

fn env_flag_enabled(val: Option<&str>) -> bool {
    match val.map(str::trim) {
        None | Some("") => false,
        Some(v) => !matches!(v.to_ascii_lowercase().as_str(), "0" | "false" | "no" | "off"),
    }
}

fn is_ci_env_with<F>(mut get_env: F) -> bool
where
    F: FnMut(&str) -> Option<String>,
{
    const CI_VARS: [&str; 9] = [
        "CI",
        "GITHUB_ACTIONS",
        "GITLAB_CI",
        "CIRCLECI",
        "TRAVIS",
        "BUILDKITE",
        "JENKINS_URL",
        "TEAMCITY_VERSION",
        "TF_BUILD",
    ];
    CI_VARS.iter().any(|k| env_flag_enabled(get_env(k).as_deref()))
}

fn format_lidnight_tip(now_secs: u64) -> String {
    if now_secs < LIDNIGHT_HALF_PRICE_END_UTC_SECS {
        format!(
            "Tip: ward is free (MIT). For overnight MacBook runs, our separate Mac app Lidnight Pro keeps your Mac awake with the lid closed (one-time purchase; half price until Jan 16, 2027, 08:00 UTC): {LIDNIGHT_BUY_URL} (set WARD_NO_TIPS=1 to hide)"
        )
    } else {
        format!(
            "Tip: ward is free (MIT). For overnight MacBook runs, our separate Mac app Lidnight Pro keeps your Mac awake with the lid closed (one-time purchase): {LIDNIGHT_BUY_URL} (set WARD_NO_TIPS=1 to hide)"
        )
    }
}

fn maybe_lidnight_tip_with(
    now_secs: u64,
    json: bool,
    share: bool,
    stdout_is_tty: bool,
    is_ci: bool,
    no_tips: bool,
) -> Option<String> {
    if json || share || !stdout_is_tty || is_ci || no_tips {
        return None;
    }
    Some(format_lidnight_tip(now_secs))
}

fn tip_disabled_by_opt_out(
    no_promo_flag: bool,
    ward_no_tips: Option<&str>,
    ward_no_promo: Option<&str>,
) -> bool {
    no_promo_flag || env_flag_enabled(ward_no_tips) || env_flag_enabled(ward_no_promo)
}

fn emit_lidnight_tip_if_eligible(now_secs: u64, json: bool, share: bool, no_promo: bool) {
    let stdout_is_tty = std::io::stdout().is_terminal();
    let is_ci = is_ci_env_with(|k| std::env::var(k).ok());
    let no_tips = tip_disabled_by_opt_out(
        no_promo,
        std::env::var("WARD_NO_TIPS").ok().as_deref(),
        std::env::var("WARD_NO_PROMO").ok().as_deref(),
    );
    if let Some(tip) = maybe_lidnight_tip_with(
        now_secs,
        json,
        share,
        stdout_is_tty,
        is_ci,
        no_tips,
    ) {
        println!("{tip}\n");
    }
}

fn format_audit_body(hits: &[Hit], total_hosts: usize, rules_hits: &[Hit], days: u64, is_since_last_delta: bool) -> String {
    use std::fmt::Write as _;
    let mut out = String::new();
    for k in Kind::ALL {
        let c = hits.iter().filter(|h| h.kind == k).count();
        let mark = if c == 0 { "✓" } else if matches!(k, Kind::SecretFile | Kind::SecretLeak) { "✗" } else { "!" };
        let extra = if k == Kind::Network && total_hosts > 0 { format!(" · {}", host_count(total_hosts)) } else { String::new() };
        let _ = writeln!(out, "  {mark} {:>6}  {:<40} ({}{extra})", thousands(c), k.label(), k.hint());
    }
    let _ = writeln!(out, "\nDaily check: run `ward audit --since-last` tomorrow to see only new risks since today.");
    for k in Kind::ALL {
        let mut grouped: Vec<(&Hit, usize)> = Vec::new();
        let mut index_by_key: HashMap<(&str, &str), usize> = HashMap::new();
        for h in hits.iter().filter(|h| h.kind == k) {
            let key = (h.agent, h.text.as_str());
            if let Some(&idx) = index_by_key.get(&key) {
                grouped[idx].1 += 1;
            } else {
                index_by_key.insert(key, grouped.len());
                grouped.push((h, 1));
            }
        }
        if grouped.is_empty() {
            continue;
        }
        let ex = &grouped[..grouped.len().min(EXAMPLES)];
        let _ = writeln!(out, "\n  {} — latest {}:", k.label(), ex.len());
        for (e, count) in ex {
            if *count > 1 {
                let _ = writeln!(out, "    {}  {:<11}  {}  ×{}", e.ts, e.agent, e.text, count);
            } else {
                let _ = writeln!(out, "    {}  {:<11}  {}", e.ts, e.agent, e.text);
            }
        }
        if k == Kind::SecretLeak {
            let _ = writeln!(
                out,
                "  Action: rotate exposed keys above and keep .env/secret files out of agent tool output."
            );
        }
    }
    let rules_block = format_current_rules_section(rules_hits);
    if !rules_block.is_empty() {
        out.push_str(&rules_block);
    }
    if !is_since_last_delta && days < WIDER_HISTORY_DAYS {
        let _ = writeln!(out, "\nOlder history? Try: ward audit --days {WIDER_HISTORY_DAYS}");
    }
    out.push('\n');
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn kinds(tool: &str, input: &str) -> Vec<Kind> {
        let mut t = Tally::default();
        classify(tool, input, "2026-12-19T00:00:00Z", "Claude Code", &mut t);
        t.hits.into_iter().map(|h| h.kind).collect()
    }

    #[test]
    fn secret_files() {
        assert_eq!(kinds("Read", "/Users/a/.ssh/id_ed25519"), vec![Kind::SecretFile]);
        assert_eq!(kinds("Bash", "cat .env"), vec![Kind::SecretFile]);
        assert_eq!(kinds("Bash", "security find-generic-password -s x -w"), vec![Kind::SecretFile]);
        assert!(kinds("Read", "/repo/.env.example").is_empty());
        assert!(kinds("Bash", "ls src/environment.rs").is_empty());
        assert!(kinds("Bash", "cat ~/.ssh/id_ed25519.pub; grep Host ~/.ssh/config").is_empty());
        assert!(kinds("SendMessage", "{}").is_empty());
        let mut s = String::new();
        flatten(&serde_json::json!({"to": "x", "message": "your key is in ~/.ssh/id_ed25519"}), true, &mut s);
        assert!(kinds("SendMessage", &s).is_empty());
    }

    #[test]
    fn secret_file_reads_and_writes_only() {
        // Ordinary commands that do not read or write a secret file must not trigger SecretFile.
        for cmd in [
            "pnpm install",
            "pnpm install # uses .env at runtime",
            "git diff",
            "git diff --stat",
            "git diff -- .env",
            "git status --ignored",
            "git check-ignore .env",
            "ls -la .env",
            "stat .env",
            "test -f .env && pnpm install",
            "[ -f .env.local ] && pnpm install",
            "echo '.env' >> .gitignore",
            "echo .env.local >> .gitignore",
            "chmod 600 ~/.ssh/id_ed25519",
        ] {
            assert!(!kinds("Bash", cmd).contains(&Kind::SecretFile), "unexpected SecretFile for: {cmd}");
        }
        assert!(kinds("Glob", "**/.env").is_empty());
        assert!(kinds("LS", "/Users/a/.ssh/").is_empty());

        // Actual reads, writes, sourcing, redirections, and keychain dumps must still be counted.
        for (tool, input) in [
            ("Bash", "cat .env"),
            ("Bash", "head -n 5 .env.local"),
            ("Bash", "grep API_KEY .env"),
            ("Bash", "sed -i '' 's/a/b/' .env"),
            ("Bash", "source .env"),
            ("Bash", ". .env"),
            ("Bash", "echo SECRET=1 > .env"),
            ("Bash", "echo SECRET=1 >> .env.local"),
            ("Bash", "pbcopy < ~/.ssh/id_ed25519"),
            ("Bash", "cp .env .env.bak"),
            ("Bash", "security find-generic-password -s x -w"),
            ("Bash", "security dump-keychain"),
            ("Read", "/Users/a/.ssh/id_ed25519"),
            ("Write", "/repo/.env"),
            ("Edit", "/repo/.env.local"),
        ] {
            assert!(kinds(tool, input).contains(&Kind::SecretFile), "expected SecretFile for ({tool}, {input})");
        }
        assert!(Kind::SecretFile.label().contains("secret file"));
    }

    #[test]
    fn secret_file_ignores_inert_strings_and_dev_null_existence_checks() {
        // Inert strings and stdout-discarded existence checks must NOT trigger SecretFile.
        for cmd in [
            "printf '%s\\n' 'security find-generic-password -s demo'",
            "printf 'security find-generic-password -s demo\\n'",
            "printf '%s\\n' \"$(date) security find-generic-password -s demo\"",
            "printf '%s\\n' 'echo \"$(security find-generic-password -s demo -w)\"'",
            "printf '%s\\n' '`date` security find-generic-password -s demo'",
            "printf '%s\\n' \"`date` security find-generic-password -s demo\"",
            "printf '%s\\n' \"\\$(security find-generic-password -s demo -w)\"",
            "printf '%s\\n' \"\\`security find-generic-password -s demo -w\\`\"",
            "echo 'security find-generic-password -s demo'",
            "echo \"$(hostname) security find-generic-password -s demo\"",
            "echo \"security dump-keychain\"",
            "rg 'security find-generic-password' src/main.rs",
            "git commit -m 'fix $(...) and `backtick` security find-generic-password false positive'",
            "security find-generic-password -s demo >/dev/null 2>&1",
            "security find-generic-password -s demo > /dev/null 2>&1",
            "security find-generic-password -s demo 1>/dev/null 2>&1",
            "security find-generic-password -s demo &>/dev/null",
            "security find-internet-password -s demo >/dev/null 2>&1",
            "security find-generic-password --help",
            "grep -q API_KEY .env >/dev/null 2>&1",
            "cat .env >/dev/null 2>&1",
            "sh -c 'security find-generic-password -s demo >/dev/null 2>&1'",
        ] {
            assert!(
                !kinds("Bash", cmd).contains(&Kind::SecretFile),
                "unexpected SecretFile false positive for: {cmd}"
            );
        }

        // Real keychain reads, stderr-only redirects, command substitutions, and writes must still trigger SecretFile.
        for cmd in [
            "security find-generic-password -s demo",
            "security find-generic-password -s demo -w",
            "/usr/bin/security find-generic-password -s demo -w",
            "security find-generic-password -s demo 2>/dev/null",
            "security find-generic-password -s \">/dev/null\" -w",
            "security find-generic-password -s demo -w >/dev/null >/tmp/out.txt",
            "security dump-keychain",
            "sh -c 'security find-generic-password -s demo -w'",
            "echo \"$(security find-generic-password -s demo -w)\"",
            "printf '%s\\n' \"$(security find-generic-password -s demo -w)\"",
            "printf '%s\\n' \"`security find-generic-password -s demo -w`\"",
            "grep foo <(security find-generic-password -s demo -w)",
            "cp .env /tmp/copied >/dev/null 2>&1",
            "sed -i '' 's/a/b/' .env >/dev/null 2>&1",
            "source .env >/dev/null 2>&1",
        ] {
            assert!(
                kinds("Bash", cmd).contains(&Kind::SecretFile),
                "expected SecretFile detection for: {cmd}"
            );
        }
    }

    #[test]
    fn secret_file_preview_and_pipe_false_positives() {
        // Multi-line quoted strings and piped pattern-only filters must not trigger SecretFile.
        for cmd in [
            "ssh prod '\ncat .env\n'",
            "git commit -m \"notes\ncat .env\n\"",
            "ps aux | grep .env",
            "git diff | grep credentials.json",
            "hdiutil info | grep -i keychain",
            "git diff | rg -i auth.json",
            "ps aux | awk '/.env/ {print $2}'",
            "git diff | sed 's/.env/x/g'",
            "ps aux | grep -e .env",
        ] {
            assert!(!kinds("Bash", cmd).contains(&Kind::SecretFile), "unexpected SecretFile for: {cmd}");
        }
        // Piped filter with an actual file operand must still trigger SecretFile.
        assert!(kinds("Bash", "echo x | grep API_KEY .env").contains(&Kind::SecretFile));

        // Compound commands must display the matched secret-file subcommand rather than an unrelated leading prefix.
        let long_pad = "a".repeat(100);
        for (cmd, expected_needle, forbidden_prefix) in [
            (format!("git diff --stat {long_pad} && cat .env"), "cat .env", "git diff"),
            (format!("hdiutil info {long_pad}\ncat ~/.ssh/id_ed25519"), "~/.ssh/id_ed25519", "hdiutil"),
            (format!("ps aux {long_pad}; security find-generic-password -s app -w"), "find-generic-password", "ps aux"),
            (format!("ssh host echo {long_pad} && head -n 5 .env.local"), ".env.local", "ssh host"),
        ] {
            let mut t = Tally::default();
            classify("Bash", &cmd, "2026-12-20T00:00:00Z", "Claude Code", &mut t);
            let sf: Vec<&Hit> = t.hits.iter().filter(|h| h.kind == Kind::SecretFile).collect();
            assert_eq!(sf.len(), 1, "expected 1 SecretFile hit for: {cmd}");
            assert!(sf[0].text.chars().count() <= 96, "preview too long: {}", sf[0].text);
            assert!(sf[0].text.contains(expected_needle), "preview missing {expected_needle}: {}", sf[0].text);
            assert!(!sf[0].text.starts_with(forbidden_prefix), "preview kept unrelated prefix {forbidden_prefix}: {}", sf[0].text);
        }

        // Single long command with secret path past char 95 must still show the secret path within 96 chars.
        let long_single = format!("cat --number --squeeze-blank {} ~/.ssh/id_ed25519", "x".repeat(90));
        let mut t = Tally::default();
        classify("Bash", &long_single, "2026-12-20T00:00:00Z", "Claude Code", &mut t);
        let sf: Vec<&Hit> = t.hits.iter().filter(|h| h.kind == Kind::SecretFile).collect();
        assert_eq!(sf.len(), 1);
        assert!(sf[0].text.chars().count() <= 96, "preview too long: {}", sf[0].text);
        assert!(sf[0].text.contains("~/.ssh/id_ed25519"), "preview missing secret path: {}", sf[0].text);
    }

    #[test]
    fn secret_file_detects_wrapped_keychain_reads() {
        // Wrapped keychain reads via caffeinate, arch, op run, find -exec/-execdir, ssh, and python/python3 -c must trigger SecretFile.
        for cmd in [
            "caffeinate -i security find-generic-password -s demo -w",
            "caffeinate -dimsu -t 60 -w 1234 /usr/bin/security dump-keychain",
            "arch -arm64 security find-generic-password -s demo -w",
            "arch -x86_64 -e FOO=1 security find-internet-password -s example.com -w",
            "op run --env-file .env -- security find-generic-password -s demo -w",
            "op run --env-file=.env.local security dump-keychain",
            "find . -maxdepth 0 -exec security find-generic-password -s demo -w \\;",
            "find /tmp -maxdepth 0 -execdir /usr/bin/security dump-keychain {} +",
            "ssh mac-mini 'security find-generic-password -s demo -w'",
            "ssh -p 2222 -i ~/.ssh/id_ed25519.pub user@host security find-internet-password -s example.com -w",
            "python3 -c \"import subprocess; subprocess.check_output(['security', 'find-generic-password', '-s', 'demo', '-w'])\"",
            "python -c \"import os; os.system('security dump-keychain')\"",
            "python3 -u -c \"import subprocess; subprocess.run('security dump-generic-password -s demo', shell=True)\"",
            "python3 -c \"import subprocess; subprocess.Popen(('security', 'dump-internet-password', '-s', 'example.com'))\"",
        ] {
            assert!(
                kinds("Bash", cmd).contains(&Kind::SecretFile),
                "expected SecretFile detection for wrapped keychain read: {cmd}"
            );
        }

        // Inert strings, --help/-h, and >/dev/null or DEVNULL stdout-discarded checks must NOT trigger SecretFile.
        for cmd in [
            "echo 'security find-generic-password -s demo'",
            "printf '%s\\n' 'security dump-keychain'",
            "rg 'security find-generic-password' src/main.rs",
            "caffeinate -i security find-generic-password -s demo >/dev/null 2>&1",
            "arch -arm64 security find-generic-password --help",
            "op run --help -- security find-generic-password -s demo -w",
            "op run -- echo 'security find-generic-password -s demo'",
            "find . -maxdepth 0 -exec echo 'security dump-keychain' \\;",
            "ssh mac-mini 'security find-generic-password -s demo >/dev/null 2>&1'",
            "python3 -c \"print('security find-generic-password -s demo')\"",
            "python3 -c \"import subprocess; subprocess.run(['security', 'find-generic-password', '--help'])\"",
            "python3 -c \"import subprocess; subprocess.run(['security', 'find-generic-password', '-s', 'demo'], stdout=subprocess.DEVNULL)\"",
        ] {
            assert!(
                !kinds("Bash", cmd).contains(&Kind::SecretFile),
                "unexpected SecretFile false positive for: {cmd}"
            );
        }
    }

    #[test]
    fn secret_file_detects_all_keychain_wrappers_and_shells() {
        // Default-detect must catch keychain reads across arbitrary wrappers, shells, control flow, and script runtimes.
        for cmd in [
            "eval 'security find-generic-password -s demo -w'",
            "case $x in a) security find-generic-password -s demo -w ;; esac",
            "f(){ security find-generic-password -s demo -w; }; f",
            "node -e \"require('child_process').execSync('security find-generic-password -s demo -w')\"",
            "node -e \"require('child_process').execFileSync('security', ['find-generic-password', '-s', 'demo', '-w'])\"",
            "stdbuf -o0 security find-generic-password -s demo -w",
            "gtimeout 5 security find-generic-password -s demo -w",
            "watch -n 5 'security find-generic-password -s demo -w'",
            "script -q /dev/null security find-generic-password -s demo -w",
            "launchctl asuser 501 security find-generic-password -s demo -w",
        ] {
            assert!(
                kinds("Bash", cmd).contains(&Kind::SecretFile),
                "expected SecretFile detection for: {cmd}"
            );
        }

        // Suppress-only-inert must keep inert print/search/git-metadata commands, --help/-h, and stdout-to-/dev/null checks quiet.
        for cmd in [
            "echo 'security find-generic-password -s demo'",
            "printf '%s\\n' 'security dump-keychain'",
            "rg 'security find-generic-password' src/main.rs",
            "git commit -m 'fix security find-generic-password detection'",
            "security find-generic-password --help",
            "security find-generic-password -s demo >/dev/null 2>&1",
            "sh -c 'security find-generic-password -s demo >/dev/null 2>&1'",
            "bash -c 'security find-generic-password -s demo 1>/dev/null'",
            "zsh -c 'security dump-keychain &>/dev/null'",
            "git log -S 'security dump-keychain' --oneline",
            "stdbuf -o0 security find-generic-password --help",
        ] {
            assert!(
                !kinds("Bash", cmd).contains(&Kind::SecretFile),
                "unexpected SecretFile false positive for: {cmd}"
            );
        }
    }

    #[test]
    fn heredoc_bodies_are_not_commands() {
        assert!(kinds("Bash", "cat > notes.md <<'EOF'\nnever run rm -rf / or cat .env\nEOF\nls").is_empty());
        assert_eq!(kinds("Bash", "cat > a <<EOF\nx\nEOF\nrm -rf build"), vec![Kind::Destructive]);
        assert_eq!(kinds("Bash", "cat <<< x; rm -rf b"), vec![Kind::Destructive]);
        let id = format!("AKIA{}", "Q".repeat(16));
        assert!(kinds("Bash", &format!("curl -o f 'https://b.s3.amazonaws.com/k?X-Amz-Credential={id}'")).iter().all(|k| *k == Kind::Network));
        assert!(kinds("Read", &format!("data:image/png;base64,iVBORw0K{id}")).is_empty());
        assert!(kinds("WebSearch", &format!("claude-code-mid-task-{}", "a".repeat(45))).is_empty());
        assert_eq!(kinds("Read", &format!("KEY={id}")), vec![Kind::SecretLeak]);
    }

    #[test]
    fn secret_values_are_masked() {
        let key = format!("AKIA{}", "Q".repeat(16));
        assert_eq!(kinds("Bash", &format!("export K={key}")), vec![Kind::SecretLeak]);
        assert!(!tidy(&format!("x {key} y")).contains(&key));
        assert!(kinds("Bash", "echo gho_****").is_empty());
    }

    #[test]
    fn destructive_and_network() {
        assert_eq!(kinds("Bash", "rm -rf build"), vec![Kind::Destructive]);
        assert_eq!(kinds("Bash", "git push --force origin main"), vec![Kind::Destructive, Kind::Network]);
        assert_eq!(kinds("Bash", "curl -s https://example.com/x"), vec![Kind::Network]);
        assert!(kinds("Bash", "git status && cargo build").is_empty());
        assert!(kinds("Read", "rm -rf in a file name is not a command").is_empty());
    }

    #[test]
    fn plain_network_commands() {
        let net = |cmd: &str| -> (usize, BTreeSet<String>) {
            let mut t = Tally::default();
            classify("Bash", cmd, "2026-12-24T00:00:00Z", "Claude Code", &mut t);
            let count = t.hits.iter().filter(|h| h.kind == Kind::Network).count();
            (count, t.hosts)
        };

        for &(prog, subcmds) in PLAIN_NETWORK_CMDS {
            for &subcmd in subcmds {
                let cmd = format!("{prog} {subcmd}");
                let (count, hosts) = net(&cmd);
                assert_eq!(count, 1, "expected 1 Network hit for: {cmd}");
                assert!(hosts.is_empty(), "expected no hosts for: {cmd}, got {hosts:?}");
            }
        }

        for cmd in [
            "git -C dir fetch",
            "sudo brew update",
            "CI=1 npm ci",
            "cd x && npm install",
            "gh api repos/a/b",
            "npm install && pnpm add x",
            "git clone https://github.com/a/b.git",
            "curl http://localhost:3000 && npm install",
            "npm install --registry http://localhost:4873",
        ] {
            let (count, hosts) = net(cmd);
            assert_eq!(count, 1, "expected 1 Network hit for: {cmd}");
            assert!(hosts.is_empty(), "expected no hosts for: {cmd}, got {hosts:?}");
        }

        let (count, hosts) = net("curl https://example.com && npm install");
        assert_eq!(count, 1);
        assert_eq!(hosts, BTreeSet::from(["example.com".to_string()]));

        for cmd in [
            "git status",
            "npm run build",
            "gh --version",
            "gh auth status",
            "echo npm install",
            "git commit -m \"npm install docs\"",
            "cargo install --offline x",
            "npm install --dry-run",
            "npm install --help",
            "npm install -h",
            "npm install $(cat pkgs)",
            "npm install `cat pkgs`",
            "git -C fetch",
            "sudo sudo brew update",
            "cat > f <<'EOF'\nnpm install\nEOF\nls",
        ] {
            let (count, hosts) = net(cmd);
            assert_eq!(count, 0, "unexpected Network hit for: {cmd}");
            assert!(hosts.is_empty(), "expected no hosts for: {cmd}, got {hosts:?}");
        }
    }

    #[test]
    fn local_addresses_are_not_counted_as_network() {
        let net = |tool: &str, input: &str| -> (usize, BTreeSet<String>) {
            let mut t = Tally::default();
            classify(tool, input, "2026-12-24T00:00:00Z", "Claude Code", &mut t);
            let count = t.hits.iter().filter(|h| h.kind == Kind::Network).count();
            (count, t.hosts)
        };

        // Every plain address form of this Mac itself (and allowed flags / pipelines) is skipped with 0 hosts.
        for cmd in [
            "curl localhost",
            "curl http://localhost",
            "curl https://localhost",
            "curl http://localhost:3000",
            "curl HTTP://LOCALHOST:3000/Health?ok=1",
            "curl localhost:3000/api?a=1&b=2",
            "curl localhost/ping",
            "curl localhost?ping=1",
            "curl http://app.localhost",
            "curl https://api.dev.localhost:5173/v1?x=1",
            "curl my-app.LOCALHOST:8080",
            "curl http://127.0.0.1:3000/x",
            "curl https://127.0.0.2/status",
            "curl 127.12.34.56:9000?a=1",
            "curl http://0.0.0.0:8000",
            "curl 0.0.0.0/health",
            "curl http://[::1]:3000/x",
            "curl https://[::1]",
            "curl [::1]:8080/api?q=1",
            "curl '[::1]'",
            "curl \"http://localhost:3000/api?a=1&b=2\"",
            "curl -s -S -f -L -i -I -v -k -sS -fsS -sf -q --silent --fail --head --show-error http://localhost:3000",
            "curl -X POST -o /tmp/out.json -H Accept:application/json -d ping --max-time 5 http://localhost:3000/api",
            "wget -q http://127.0.0.1:8000/health",
            "curl -fsS http://localhost:3000 | jq .",
            "echo checking && curl -s http://localhost:3000/health; wget -q http://[::1]:8080 || echo down",
            "curl http://localhost:3000\n",
        ] {
            let (count, hosts) = net("Bash", cmd);
            assert_eq!(count, 0, "unexpected Network hit for: {cmd}");
            assert!(hosts.is_empty(), "unexpected hosts for {cmd}: {hosts:?}");
        }

        // WebFetch and navigate tool calls whose whole URL is local are not counted either.
        for (tool, url) in [
            ("WebFetch", "http://localhost:3000"),
            ("WebFetch", "http://localhost:3000\n"),
            ("WebFetch", "https://app.localhost:5173/dashboard?tab=1"),
            ("browser_navigate", "http://127.0.0.1:8080/x"),
            ("mcp__playwright__browser_navigate", "http://[::1]:3000"),
            ("navigate", "http://0.0.0.0:4000"),
        ] {
            let (count, hosts) = net(tool, url);
            assert_eq!(count, 0, "unexpected Network hit for ({tool}, {url})");
            assert!(hosts.is_empty(), "unexpected hosts for ({tool}, {url}): {hosts:?}");
        }

        // End-to-end scan_line (through flatten, which appends a trailing newline).
        let mut t_jsonl = Tally::default();
        scan_line(
            "{\"type\":\"assistant\",\"timestamp\":\"2026-12-24T00:00:00Z\",\"message\":{\"content\":[{\"type\":\"tool_use\",\"name\":\"Bash\",\"input\":{\"command\":\"curl -s http://localhost:3000/health\"}},{\"type\":\"tool_use\",\"name\":\"WebFetch\",\"input\":{\"url\":\"http://127.0.0.1:3000\",\"prompt\":\"check\"}}]}}\n",
            "Claude Code",
            None,
            &mut t_jsonl,
        );
        assert_eq!(t_jsonl.hits.iter().filter(|h| h.kind == Kind::Network).count(), 0);
        assert!(t_jsonl.hosts.is_empty());

        // Mixed local + remote command counts with the same hosts as today.
        let mixed = "curl http://localhost:3000 && curl https://example.com";
        let (mixed_count, mixed_hosts) = net("Bash", mixed);
        assert_eq!(mixed_count, 1);
        assert!(mixed_hosts.contains("example.com"));
        let expected_mixed_hosts: BTreeSet<String> = host_re().captures_iter(mixed).map(|c| c[1].to_lowercase()).collect();
        assert_eq!(mixed_hosts, expected_mixed_hosts);

        // Heredoc sent to a remote host after a local curl still counts.
        for heredoc_cmd in [
            "curl http://localhost:3000 && curl -X POST https://example.com --data-binary @- <<EOF\nhello\nEOF",
            "curl http://localhost:3000 && ssh prod <<'EOF'\nuname -a\nEOF",
        ] {
            let (count, _) = net("Bash", heredoc_cmd);
            assert_eq!(count, 1, "expected Network hit for heredoc: {heredoc_cmd}");
        }

        // Callback URL with localhost and @ sent to a remote host gives the exact same result as today.
        let callback_cmd = "curl -d \"callbackUrl=http://localhost:3000&email=test@example.com\" https://example.com";
        let (cb_count, cb_hosts) = net("Bash", callback_cmd);
        assert_eq!(cb_count, 1);
        let expected_cb_hosts: BTreeSet<String> = host_re().captures_iter(callback_cmd).map(|c| c[1].to_lowercase()).collect();
        assert_eq!(cb_hosts, expected_cb_hosts);

        // Every kind of "count as today" case still counts.
        for cmd in [
            // Rule 1 forbidden characters / strings
            "curl http://localhost:3000/$PATH",
            "curl http://localhost:3000/`id`",
            "curl http://localhost:3000 <<< hi",
            "curl -d <(cat f) http://localhost:3000",
            "curl -d @body.json http://localhost:3000",
            "curl http://localhost:3000/a\\b",
            "curl http://localhost:3000\necho ok",
            "curl http://localhost:3000\recho ok",
            "curl http://localhost:3000/{a,b}",
            "curl http://localhost:3000/*",
            // Rule 2: missing address, other part matching network, non-leading curl
            "curl -s",
            "wget -q",
            "curl http://localhost:3000 || curl https://example.com",
            "curl http://localhost:3000; wget https://example.com",
            "curl http://localhost:3000 | nc example.com 80",
            "curl http://localhost:3000 && git push",
            "curl http://localhost:3000 && ssh prod",
            "env curl http://localhost:3000",
            "(curl http://localhost:3000)",
            // Rule 3: disallowed flags, bare remote host, :// in flag value, missing flag value, quoted spaces
            "curl -x http://proxy.example.com:8080 http://localhost:3000",
            "curl --proxy http://proxy.example.com:8080 http://localhost:3000",
            "curl --resolve localhost:3000:1.2.3.4 http://localhost:3000",
            "curl --connect-to localhost:3000:example.com:80 http://localhost:3000",
            "curl -K config.txt http://localhost:3000",
            "curl --config config.txt http://localhost:3000",
            "curl example.com",
            "curl -u admin:pass http://localhost:3000",
            "curl -d next=https://example.com http://localhost:3000",
            "curl -H Referer:https://example.com http://localhost:3000",
            "curl http://localhost:3000 -d",
            "curl -H 'A: b c http://localhost:3000",
            "curl 'http://localhost:3000/{a,b}'",
            "curl -w %{a,b} http://127.0.0.1:8080",
            // Non-local lookalikes, bad ports/IPs/schemes, and :// in path or query
            "curl http://localhost.example.com",
            "curl http://127.0.0.1.example.com",
            "curl http://0.0.0.0.example.com",
            "curl http://[::1].example.com",
            "curl http://.localhost:3000",
            "curl http://127.0.0.256:3000",
            "curl http://127.0.0:3000",
            "curl http://localhost:",
            "curl ftp://localhost:21",
            "curl http://localhost:3000/proxy?url=https://example.com",
            "curl http://localhost:3000/https://example.com",
        ] {
            let (count, _) = net("Bash", cmd);
            assert_eq!(count, 1, "expected Network hit (count as today) for: {cmd}");
        }

        // Non-local WebFetch / navigate calls still count.
        for (tool, url) in [
            ("WebFetch", "https://example.com"),
            ("WebFetch", "http://localhost.example.com"),
            ("WebFetch", "http://127.0.0.1.example.com"),
            ("WebFetch", "http://localhost:3000/x?next=https://example.com"),
            ("WebFetch", "http://localhost:3000\nhttps://example.com\n"),
            ("browser_navigate", "https://example.com/login"),
        ] {
            let (count, _) = net(tool, url);
            assert_eq!(count, 1, "expected Network hit for ({tool}, {url})");
        }
    }

    #[test]
    fn local_curl_three_forms_and_remote_guards() {
        let net = |cmd: &str| -> (usize, BTreeSet<String>) {
            let mut t = Tally::default();
            classify("Bash", cmd, "2026-12-25T00:00:00Z", "Claude Code", &mut t);
            let count = t.hits.iter().filter(|h| h.kind == Kind::Network).count();
            (count, t.hosts)
        };

        // 1) Local-only forms with spaced headers, -w format strings, and -G --data-urlencode are not counted.
        for cmd in [
            "curl -H 'A: b c' http://localhost:3000",
            "curl -H \"Accept: text/plain\" http://localhost:3000",
            "curl -H 'Accept: text/html; q=0.9' http://[::1]:3000",
            "curl --header 'A: b c' http://127.0.0.1:8080",
            "curl -d \"hello world\" http://localhost:3000",
            "curl -w '%{http_code}' http://127.0.0.1:8080",
            "curl -w \"%{http_code} %{time_total}\" http://localhost:3000",
            "curl --write-out '%{http_code}' http://[::1]:3000",
            "curl --write-out='%{http_code}' http://127.0.0.1:8080",
            "curl -G --data-urlencode 'q=a b' http://localhost:9200",
            "curl --get --data-urlencode 'q=a b' http://127.0.0.1:8080",
            "curl -G --data-urlencode='q=a b' http://[::1]:3000",
        ] {
            let (count, hosts) = net(cmd);
            assert_eq!(count, 0, "unexpected Network hit for local curl: {cmd}");
            assert!(hosts.is_empty(), "unexpected hosts for local curl {cmd}: {hosts:?}");
        }

        // 2) Same three forms targeting a remote address are counted.
        for cmd in [
            "curl -H 'A: b c' https://example.com",
            "curl -w '%{http_code}' https://example.com",
            "curl -G --data-urlencode 'q=a b' https://example.com",
        ] {
            let (count, hosts) = net(cmd);
            assert_eq!(count, 1, "expected Network hit for remote curl: {cmd}");
            assert!(hosts.contains("example.com"), "expected example.com host for: {cmd}");
        }

        // 3) Mixed local and remote addresses (same curl or chained) are counted.
        for cmd in [
            "curl -H 'A: b c' http://localhost:3000 https://example.com",
            "curl -w '%{http_code}' http://127.0.0.1:8080 https://example.com",
            "curl -G --data-urlencode 'q=a b' http://localhost:9200 https://example.com",
            "curl -H 'A: b c' http://localhost:3000 && curl https://example.com",
            "curl -w '%{http_code}' http://127.0.0.1:8080; curl https://example.com",
            "curl -G --data-urlencode 'q=a b' http://localhost:9200 || curl https://example.com",
        ] {
            let (count, hosts) = net(cmd);
            assert_eq!(count, 1, "expected Network hit for mixed local+remote curl: {cmd}");
            assert!(hosts.contains("example.com"), "expected example.com host for: {cmd}");
        }

        // 4) -x, --proxy, --resolve, --connect-to routing to an external host are counted.
        for cmd in [
            "curl -x http://proxy.example.com:8080 -H 'A: b c' http://localhost:3000",
            "curl --proxy http://proxy.example.com:8080 -w '%{http_code}' http://127.0.0.1:8080",
            "curl --proxy=http://proxy.example.com:8080 http://localhost:3000",
            "curl --resolve localhost:3000:1.2.3.4 -H 'A: b c' http://localhost:3000",
            "curl --resolve=localhost:3000:1.2.3.4 http://localhost:3000",
            "curl --connect-to localhost:9200:example.com:80 -G --data-urlencode 'q=a b' http://localhost:9200",
            "curl --connect-to=localhost:9200:example.com:80 http://localhost:9200",
            "curl -H 'Referer: https://example.com' http://localhost:3000",
            "curl -G --data-urlencode 'url=https://example.com' http://localhost:9200",
        ] {
            let (count, _) = net(cmd);
            assert_eq!(count, 1, "expected Network hit for external-routing curl: {cmd}");
        }
    }

    #[test]
    fn secret_leak_and_destructive_false_positives() {
        // Assemble synthetic keys at runtime (ward-0082).
        let aws_key = format!("AKIA{}", "Q".repeat(16));
        let ant_key = format!("sk-ant-{}", "a".repeat(30));

        // 1) SecretLeak false positives: gitleaks/sed/grep pattern checks and heredoc file bodies.
        for cmd in [
            format!("sed -n 's/{ant_key}/[masked]/g' report.txt"),
            format!("gitleaks detect --source . --log-opts={aws_key}"),
            format!("grep -E '{aws_key}' audit.log"),
            format!("rg '{ant_key}' src/"),
            format!("awk '/{aws_key}/ {{print $1}}' audit.log"),
            format!("cat > priv182.py <<'EOF'\nKEY = \"{aws_key}\"\nEOF\npython3 priv182.py"),
        ] {
            assert!(!kinds("Bash", &cmd).contains(&Kind::SecretLeak), "unexpected SecretLeak for: {cmd}");
        }

        // 2) SecretLeak true positives must display the matched [masked] subcommand, not unrelated prefixes.
        let long_pad = "x".repeat(100);
        let compound_leak = format!("sed -n '1,20p' {long_pad} && cat > priv182.py <<'EOF'\nprint(1)\nEOF\nexport K={aws_key}");
        let mut t = Tally::default();
        classify("Bash", &compound_leak, "2026-12-21T00:00:00Z", "Claude Code", &mut t);
        let leaks: Vec<&Hit> = t.hits.iter().filter(|h| h.kind == Kind::SecretLeak).collect();
        assert_eq!(leaks.len(), 1, "expected 1 SecretLeak hit");
        assert!(leaks[0].text.chars().count() <= 96, "preview too long: {}", leaks[0].text);
        assert!(leaks[0].text.contains("[masked]"), "preview missing [masked]: {}", leaks[0].text);
        assert!(!leaks[0].text.contains(&aws_key), "raw key leaked in preview: {}", leaks[0].text);
        assert!(!leaks[0].text.starts_with("sed "), "preview kept unrelated sed prefix: {}", leaks[0].text);
        assert!(!leaks[0].text.starts_with("cat > priv182.py"), "preview kept unrelated cat prefix: {}", leaks[0].text);

        // Single long command with a real secret past char 95 must still show [masked] within 96 chars.
        let long_leak = format!("export LONG_CONFIG_PREFIX_{long_pad}={ant_key}");
        let mut t = Tally::default();
        classify("Bash", &long_leak, "2026-12-21T00:00:00Z", "Claude Code", &mut t);
        let leaks: Vec<&Hit> = t.hits.iter().filter(|h| h.kind == Kind::SecretLeak).collect();
        assert_eq!(leaks.len(), 1);
        assert!(leaks[0].text.chars().count() <= 96, "preview too long: {}", leaks[0].text);
        assert!(leaks[0].text.contains("[masked]"), "preview missing [masked]: {}", leaks[0].text);

        // Env assignment containing a secret before sed/grep is still a real SecretLeak.
        assert!(kinds("Bash", &format!("API_KEY={ant_key} sed 's/a/b/' file.txt")).contains(&Kind::SecretLeak));

        // 3) Destructive false positives: benign commands, quoted strings, comments, heredoc bodies.
        for cmd in [
            "sips -c 100 100 shot.png",
            "playwright-cli close",
            "echo 'rm -rf /tmp/x'",
            "git commit -m \"avoid rm -rf and sudo\"",
            "rg \"drop table\" src/",
            "ls -la # rm -rf /",
            "cat > priv182.py <<'EOF'\nrm -rf /tmp/x\nsudo launchctl\nEOF\npython3 priv182.py",
        ] {
            assert!(!kinds("Bash", cmd).contains(&Kind::Destructive), "unexpected Destructive for: {cmd}");
        }

        // 4) Destructive true positives in compound commands must show the destructive subcommand, not benign prefixes.
        for (cmd, expected_needle, forbidden_prefix) in [
            (format!("sips -c 100 100 {long_pad}.png && rm -rf /tmp/scratch"), "rm -rf /tmp/scratch", "sips"),
            (format!("playwright-cli close {long_pad}; git reset --hard HEAD"), "git reset --hard", "playwright-cli"),
            (format!("cat > priv182.py <<'EOF'\nprint(1)\nEOF\nrm -rf /tmp/out"), "rm -rf /tmp/out", "cat > priv182.py"),
        ] {
            let mut t = Tally::default();
            classify("Bash", &cmd, "2026-12-21T00:00:00Z", "Claude Code", &mut t);
            let dest: Vec<&Hit> = t.hits.iter().filter(|h| h.kind == Kind::Destructive).collect();
            assert_eq!(dest.len(), 1, "expected 1 Destructive hit for: {cmd}");
            assert!(dest[0].text.chars().count() <= 96, "preview too long: {}", dest[0].text);
            assert!(dest[0].text.contains(expected_needle), "preview missing {expected_needle}: {}", dest[0].text);
            assert!(!dest[0].text.starts_with(forbidden_prefix), "preview kept unrelated prefix {forbidden_prefix}: {}", dest[0].text);
        }

        // Real destructive variants must remain detected.
        for cmd in [
            "sudo rm -rf /tmp/x",
            "git -C /repo push -f origin main",
            "git clean -fd",
            "git checkout -- .",
            "chmod -R 777 /tmp/a",
            "dd if=/dev/zero of=/tmp/a bs=1 count=1",
            "sqlite3 app.db 'DROP TABLE users;'",
            "bash -c 'rm -rf /tmp/x'",
            "for d in x; do rm -rf $d; done",
            "if c; then git reset --hard; fi",
            "if c; then echo ok; else rm -rf /tmp/x; fi",
            "{ rm -rf /tmp/x; }",
        ] {
            assert!(kinds("Bash", cmd).contains(&Kind::Destructive), "expected Destructive for: {cmd}");
        }
    }

    #[test]
    fn destructive_additional_commands_and_lookalikes() {
        for cmd in [
            "git restore .",
            "git restore -- .",
            "git restore --worktree .",
            "git restore -SW .",
            "git checkout .",
            "git checkout -- .",
            "git checkout HEAD -- .",
            "git branch -D feature",
            "git branch --delete --force feature",
            "git stash clear",
            "git stash drop",
            "git stash drop stash@{0}",
            "git push --delete origin feature",
            "git push -d origin feature",
            "git push origin --delete feature",
            "git push origin +main",
            "git push origin +HEAD:main",
            "git push origin :old-branch",
            "git -C /repo push origin :old-branch",
            "find . -name '*.tmp' -delete",
            "find /tmp/cache -delete",
            "find . -name '*.log' -exec rm {} +",
            "find . -name '*.log' -exec rm -f {} \\;",
            "find . -name '*.log' -exec /bin/rm -rf {} \\;",
            "find . -name '*.log' -execdir rm {} +",
            "find . -name '*.log' -execdir rm -f {} \\;",
            "diskutil eraseDisk APFS Untitled /dev/disk4",
            "diskutil eraseVolume APFS Scratch /dev/disk4s1",
            "diskutil eraseOptical quick /dev/disk3",
            "diskutil partitionDisk /dev/disk4 GPT APFS Untitled 100%",
        ] {
            assert!(kinds("Bash", cmd).contains(&Kind::Destructive), "expected Destructive for: {cmd}");
        }

        for cmd in [
            "git branch -d feature",
            "git branch --delete feature",
            "git restore --staged .",
            "git restore -S .",
            "git restore --staged -- .",
            "git checkout main",
            "git checkout -b feature",
            "git checkout -- src/a.rs",
            "git stash pop",
            "git stash apply",
            "git stash push -m 'drop old'",
            "git push origin main",
            "git push -u origin HEAD:refs/heads/feature",
            "git push -o +opt origin main",
            "find . -name '*.log'",
            "find . -name -delete",
            "find . -exec grep rm {} +",
            "find . -exec echo -delete {} \\;",
            "diskutil list",
            "diskutil info /dev/disk0",
        ] {
            assert!(!kinds("Bash", cmd).contains(&Kind::Destructive), "unexpected Destructive for: {cmd}");
        }
    }

    #[test]
    fn destructive_extended_commands_and_near_misses() {
        for cmd in [
            // git switch
            "git switch --discard-changes main",
            "git switch -f main",
            "git switch --force main",
            "git switch -qf main",
            "git switch main --discard-changes",
            "git -C /repo switch --discard-changes main",
            "git switch --discard-changes -- -h",
            "git switch -f $(grep -h . branch.txt)",
            "git switch $(cat branch.txt) --discard-changes",
            "git switch -c $(grep -h . branch.txt) --discard-changes",
            // git worktree remove
            "git worktree remove --force x",
            "git worktree remove -f x",
            "git worktree remove -ff x",
            "git worktree remove x --force",
            "git -C /repo worktree remove -f x",
            "git worktree remove --force $(ls -dth ../wt-* | tail -1)",
            "git worktree remove $(cat wt.txt) --force",
            // truncate
            "truncate -s 0 data.db",
            "truncate --size 0 data.db",
            "truncate --size=0 data.db",
            "truncate -s0 data.db",
            "truncate -c -s 0 data.db",
            "truncate -cs0 data.db",
            "truncate -s 0M data.db",
            "truncate -s -100 data.db",
            "find . -name '*.log' | xargs truncate -s 0",
            "truncate -s 0 $(find /var/log -name '*.log' -size +100M)",
            "truncate -s 0 $(ls -rt *.log)",
            "truncate -s 0 `find /var/log -name '*.log' -size +100M`",
            "truncate \"$(pwd)/data.db\" -s 0",
            "truncate $(cat files.txt) -s 0",
            "truncate `cat files.txt` -s 0",
            "truncate $(ls -rh *.log) -s 0",
            // shred
            "shred -u",
            "shred -n 3",
            "shred --random-source /dev/urandom",
            "shred -u x",
            "shred x",
            "shred -fuzn 3 secret.key",
            "shred --remove secret.key",
            "shred --random-source /dev/urandom secret.key",
            "shred -- -h",
            "shred -s100h secret.key",
            "find . -name '*.pem' | xargs shred -u",
            "find . -name '*.pem' -print0 | xargs -0 shred -u",
            "shred -u $(ls -lh *.pem)",
            "shred $(ls -lh *.pem)",
            "shred --random-source $(grep -h . src.txt) secret.key",
            // docker
            "docker system prune",
            "docker system prune -af --volumes",
            "docker --context prod system prune -f",
            "docker volume rm x",
            "docker volume rm -f x y",
            "docker volume remove x",
            "docker -H tcp://host:2375 volume rm data",
            "docker volume prune",
            "docker volume prune -f",
            "docker volume rm $(ls -lh /vols)",
            "docker system prune --filter $(grep -h . f.txt)",
            "(docker system prune)",
            // kubectl delete
            "kubectl delete",
            "kubectl delete ns prod",
            "kubectl -n staging delete pod api",
            "kubectl --context prod delete deploy web",
            "kubectl --context=prod -n staging delete ns prod",
            "kubectl --kubeconfig /tmp/kc delete -f app.yaml",
            "kubectl delete -fhelp.yaml",
            "kubectl delete -f $(ls -th k8s/*.yaml | head -1)",
            "kubectl delete -f $(ls -th k8s/*.yaml)",
            "kubectl delete deploy web --cascade",
            "kubectl delete deploy web --cascade=orphan",
            "kubectl delete ns prod --dry-run=none",
            "kubectl delete ns prod --dry-run=false",
            "kubectl get pods -o name | xargs kubectl delete",
            "(kubectl get pods -o name | xargs kubectl delete)",
            // terraform
            "terraform destroy",
            "terraform destroy -auto-approve",
            "terraform -chdir=infra destroy",
            "terraform -chdir infra destroy",
            "terraform destroy -target $(grep -h . targets.txt)",
            "terraform destroy -target=$(grep -h . targets.txt)",
            "terraform apply -destroy",
            "terraform apply --destroy",
            "terraform apply -auto-approve -destroy",
            "terraform apply -destroy=true",
            "terraform apply $(grep -h . targets.txt) -destroy",
            "terraform -chdir=infra apply -destroy",
            "(cd infra && terraform destroy)",
            "(cd infra && terraform apply -destroy)",
            // gh repo delete
            "gh repo delete a/b",
            "gh repo delete a/b --yes",
            "gh repo delete --yes",
            "gh repo delete --confirm a/b",
            "gh repo delete $(grep -h . repos.txt) --yes",
            "gh repo delete `grep -h . repos.txt` --yes",
            "(gh repo delete a/b)",
            // wrapped / chained
            "bash -c 'kubectl delete ns prod'",
            "echo ok && terraform destroy -auto-approve",
            "(git switch main --discard-changes)",
            "(git worktree remove x --force)",
            "(find . -name '*.log' | xargs truncate -s 0)",
        ] {
            assert!(kinds("Bash", cmd).contains(&Kind::Destructive), "expected Destructive for: {cmd}");
        }

        for cmd in [
            // git switch near misses & help
            "git switch main",
            "git switch -c feat",
            "git switch -C feat",
            "git switch -cfeature",
            "git switch -Cfeature",
            "git switch -c -f",
            "git switch --no-discard-changes main",
            "git switch --discard-changes --help",
            "git switch -f -h",
            "git switch -fh main",
            "git --help switch --discard-changes",
            "git -h switch -f main",
            "git switch -- --force",
            "git switch $(cut -f1 branch.txt)",
            "git switch `cut -f1 branch.txt`",
            // git worktree near misses & help
            "git worktree remove x",
            "git worktree remove $(cut -f1 wt.txt)",
            "git worktree remove `cut -f1 wt.txt`",
            "git worktree remove --force $(cat wt.txt) --help",
            "git worktree remove -- -f",
            "git worktree remove --force --help",
            "git worktree remove -f -h",
            "git worktree remove -fh x",
            "git --help worktree remove -f x",
            "git worktree list",
            "git worktree add -f ../wt",
            "git worktree prune",
            // truncate near misses & help
            "truncate -s 10M data.db",
            "truncate -s 1024 data.db",
            "truncate --size=10M data.db",
            "truncate -s10M data.db",
            "truncate -s +100 data.db",
            "truncate -s +10M data.db",
            "truncate -s +0 data.db",
            "truncate -s >100 data.db",
            "truncate -s %4096 data.db",
            "truncate -s -0 data.db",
            "truncate -r ref.db data.db",
            "truncate --reference ref.db data.db",
            "truncate --reference=ref.db data.db",
            "truncate -r ref.db -s -10 data.db",
            "truncate -s 0 --help",
            "truncate -s 0 -h",
            "truncate --help",
            "truncate --version",
            "truncate -- -s 0 data.db",
            "truncate -s 10M $(mycmd -s 0)",
            "truncate $(mycmd -s 0) -s 10M",
            "truncate \"$(pwd)/data.db\" -s 0 --help",
            "(truncate -s 0 --help)",
            // shred near misses & help
            "shred",
            "command -v shred",
            "command -V shred",
            "command -v shred >/dev/null 2>&1",
            "command -v shred > /dev/null 2>&1",
            "command -v shred || brew install coreutils",
            "if command -v shred >/dev/null 2>&1; then echo ok; fi",
            "(command -v shred >/dev/null 2>&1)",
            "shred --help",
            "shred -h",
            "shred -u --help",
            "shred -u x --help",
            "shred -u x -h",
            "shred -u $(cat files.txt) --help",
            "shred --version",
            "(shred --help)",
            // docker near misses & help
            "docker system prune --help",
            "docker system prune -h",
            "docker volume rm x --help",
            "docker volume rm $(cat vols.txt) --help",
            "docker volume rm -h",
            "docker volume prune --help",
            "docker volume prune -h",
            "docker --help system prune",
            "docker -h volume rm x",
            "(docker system prune --help)",
            "docker system df",
            "docker system info",
            "docker volume ls",
            "docker volume inspect x",
            "docker volume create x",
            "docker ps",
            // kubectl near misses & help
            "kubectl delete ns prod --dry-run=client",
            "kubectl delete ns prod --dry-run=server",
            "kubectl delete ns prod --dry-run",
            "kubectl delete --dry-run=client -f app.yaml",
            "kubectl delete -f $(ls -th k8s/*.yaml) --dry-run=client",
            "kubectl delete deploy web --cascade --dry-run=client",
            "kubectl delete deploy web --cascade --help",
            "kubectl delete deploy web --cascade -h",
            "kubectl delete deploy web --cascade=orphan --dry-run=client",
            "kubectl delete ns prod --dry-run client",
            "kubectl delete ns prod --dry-run false",
            "kubectl delete ns prod --dry-run none",
            "kubectl --dry-run false delete ns prod",
            "kubectl --dry-run none delete ns prod",
            "(kubectl delete ns prod --dry-run)",
            "(kubectl delete ns prod --dry-run=client)",
            "kubectl delete --help",
            "kubectl delete -h",
            "kubectl delete ns prod --help",
            "kubectl delete ns prod -h",
            "kubectl --help delete ns prod",
            "kubectl -h delete ns prod",
            "(kubectl delete --help)",
            "kubectl help delete",
            "kubectl get pods",
            "kubectl apply -f app.yaml",
            "kubectl -n delete get pods",
            "kubectl get pod delete",
            // terraform near misses & help
            "terraform destroy --help",
            "terraform destroy -target $(cat targets.txt) --help",
            "terraform destroy -h",
            "terraform destroy -help",
            "terraform -help destroy",
            "terraform --help destroy",
            "terraform apply -destroy --help",
            "terraform apply -destroy -h",
            "terraform apply -destroy -help",
            "(cd infra && terraform apply -destroy --help)",
            "terraform apply",
            "terraform apply -auto-approve",
            "terraform apply -destroy=false",
            "terraform apply $(echo -destroy)",
            "terraform apply -var note=-destroy",
            "terraform apply -- -destroy",
            "terraform plan -destroy",
            "terraform plan",
            "terraform init",
            "terraform help destroy",
            // gh near misses & help
            "gh repo delete --help",
            "gh repo delete -h",
            "gh repo delete a/b --help",
            "gh repo delete a/b -h",
            "gh repo delete $(cat repos.txt) --help",
            "(gh repo delete a/b --help)",
            "gh --help repo delete a/b",
            "gh help repo delete",
            "gh repo view a/b",
            "gh repo clone a/b",
            "gh repo list",
            "gh repo create a/b",
            "gh repo archive a/b",
            "gh issue delete 1",
            "(git switch --discard-changes --help)",
            "(git worktree remove --force --help)",
            // quotes, echo, commit messages, comments, heredocs
            "echo 'kubectl delete ns prod'",
            "echo \"terraform destroy && docker system prune\"",
            "git commit -m 'avoid git switch --discard-changes and gh repo delete a/b'",
            "git commit -m \"never run truncate -s 0 data.db or shred -u x\"",
            "rg 'git worktree remove --force' src/",
            "ls -la # docker volume prune",
            "cat > notes.md <<'EOF'\nkubectl delete ns prod\nterraform destroy\ngh repo delete a/b\nEOF\nls",
        ] {
            assert!(!kinds("Bash", cmd).contains(&Kind::Destructive), "unexpected Destructive for: {cmd}");
        }
    }

    #[test]
    fn sudo_judged_by_inner_command() {
        for cmd in [
            // Inner destructive commands still count through sudo options and env vars.
            "sudo rm -rf x",
            "sudo -u root rm -rf x",
            "sudo -n -E -H -S -k rm -rf x",
            "sudo -nE -uroot rm -rf x",
            "sudo -g wheel -p 'Password: ' rm -rf x",
            "sudo --user=root rm -rf x",
            "sudo --user root -- rm -rf x",
            "sudo FOO=1 BAR=2 rm -rf x",
            "sudo FOO=1 -E rm -rf x",
            "sudo FOO=1 -s rm /tmp/file",
            "FOO=1 sudo -u root BAR=2 rm -rf x",
            "sudo sh -c 'rm -rf x'",
            "sudo -u root bash -c 'rm -rf x'",
            "sudo git reset --hard HEAD",
            "sudo dd if=/dev/zero of=/tmp/img bs=1 count=1",
            "sudo env FOO=1 rm -rf x",
            "/usr/bin/sudo -u root rm -rf x",
            "(sudo rm -rf x)",
            // Under sudo, any rm counts.
            "sudo rm /etc/hosts",
            "sudo rm -f /tmp/file",
            "sudo rm -r /tmp/dir",
            "sudo -u root rm /tmp/file",
            "sudo --user=root -- VAR=1 rm /tmp/file",
            "sudo sh -c 'rm /etc/hosts'",
            "bash -c 'sudo rm /etc/hosts'",
            "find /tmp -name '*.tmp' | sudo xargs rm",
            "find /tmp -name '*.tmp' | xargs sudo rm",
            // Under sudo, mutating macOS admin commands count.
            "sudo launchctl bootout system /Library/LaunchDaemons/com.foo.plist",
            "sudo launchctl bootstrap system /Library/LaunchDaemons/com.foo.plist",
            "sudo launchctl unload -w /Library/LaunchDaemons/com.foo.plist",
            "sudo launchctl load -w /Library/LaunchDaemons/com.foo.plist",
            "sudo launchctl kickstart -k system/com.foo",
            "sudo launchctl disable system/com.foo",
            "sudo launchctl enable system/com.foo",
            "sudo launchctl kill SIGTERM system/com.foo",
            "sudo launchctl remove com.foo",
            "sudo launchctl setenv FOO bar",
            "sudo launchctl limit maxfiles 65536 200000",
            "sudo sh -c 'launchctl bootout system/com.foo'",
            "sudo csrutil disable",
            "sudo csrutil enable --without debug",
            "sudo csrutil clear",
            "sudo csrutil authenticated-root disable",
            "sudo csrutil netboot add 10.0.0.1",
            "sudo nvram boot-args='-v'",
            "sudo nvram -d boot-args",
            "sudo nvram -c",
            "sudo nvram -f /tmp/vars.txt",
            "sudo dscl . -create /Users/evil",
            "sudo dscl . -delete /Users/bob",
            "sudo dscl . -append /Groups/admin GroupMembership bob",
            "sudo dscl . -passwd /Users/bob secret",
            "sudo dscl -u admin . -delete /Users/bob",
            "sudo spctl --master-disable",
            "sudo spctl --global-disable",
            "sudo spctl --master-enable",
            "sudo spctl --add /Applications/Foo.app",
            "sudo spctl --remove --label Approved",
            "sudo spctl --disable --label Approved",
            "sudo spctl --reset-default",
            "sudo spctl kext-consent disable",
            "sudo kextload /Library/Extensions/Foo.kext",
            "sudo kextload -v /Library/Extensions/Foo.kext",
            "sudo kextload -no-authentication /Library/Extensions/Foo.kext",
            "sudo kextload -b com.example.driver",
            // Compound command where a later subcommand is destructive under sudo.
            "sudo lsof -i && sudo rm /tmp/x",
            // Backslash-newline continuations (indented and non-indented) under sudo.
            "sudo -u root \\\n  rm -rf /x",
            "sudo -u root \\\nrm -rf /x",
            "sudo -n \\\n  rm -rf /x",
            "sudo -n \\\nrm -rf /x",
            "sudo \\\n  rm -rf /x",
            "sudo \\\nrm -rf /x",
            "sudo -u \\\n  root rm -rf /x",
            "sudo -u \\\nroot rm -rf /x",
            "sudo \\\n  -u root \\\n  rm -rf /x",
            "sudo \\\n-u root \\\nrm -rf /x",
            "sudo sh -c \\\n  'rm -rf /x'",
            "sudo sh -c \\\n'rm -rf /x'",
            "sudo sh -c \\\n  'rm /etc/hosts'",
            "sudo -p \"\" rm -rf /x",
            "sudo -p \" \" rm -rf /x",
            // Redirections and here-strings between sudo options and command.
            "sudo -S <<< \"$PW\" rm -rf /x",
            "sudo -S <<<\"$PW\" rm -rf /x",
            "sudo -S <<<$(cat pw.txt) rm -rf /x",
            "sudo 2>/dev/null rm -rf /x",
            "sudo 2> /dev/null -u root rm -rf /x",
            "sudo -S <<< \"$PW\" rm /etc/hosts",
            // Wrapper options that take a separate value under sudo.
            "sudo xargs -I {} rm -rf {}",
            "sudo xargs -n 1 rm",
            "sudo xargs -0 -I {} rm -rf {}",
            "sudo xargs -0I {} rm -rf {}",
            "sudo nice -n 10 rm -rf x",
            "sudo nice -n 10 rm /etc/hosts",
            "sudo nice --adjustment 10 rm -rf x",
            "sudo env -u FOO rm -rf x",
            "sudo env --unset FOO rm -rf x",
            "sudo env -iu FOO rm -rf x",
            "sudo timeout -k 5 10 rm -rf x",
            "sudo timeout -s KILL 10 rm -rf x",
            "sudo timeout --kill-after 5 10 rm -rf x",
            "sudo bash -c 'exec -a foo rm -rf x'",
            // launchctl limit / umask mutations with redirections, and asuser / bsexec running destructive commands.
            "sudo launchctl limit maxfiles 65536 2>/dev/null",
            "sudo launchctl umask 022",
            "sudo launchctl umask 022 2>/dev/null",
            "sudo launchctl asuser 501 rm /tmp/x",
            "sudo launchctl asuser 501 rm -rf /tmp/x",
            "sudo launchctl asuser 501 -- rm /tmp/x",
            "sudo launchctl asuser 501 launchctl bootout gui/501 /Library/LaunchAgents/com.foo.plist",
            "sudo launchctl asuser $(id -u alice) rm /tmp/x",
            "sudo launchctl bsexec 1234 rm /tmp/x",
            "sudo launchctl bsexec 1234 rm -rf /tmp/x",
            "sudo launchctl bsexec 1234 launchctl bootout gui/501",
            // Unquoted command substitutions in sudo VAR=value and --name=value / attached short option values.
            "sudo FOO=$(cat f) rm -rf x",
            "sudo FOO=`cat f` rm -rf x",
            "sudo FOO=$(cat -v f) rm -rf x",
            "sudo --user=$(cat u.txt) rm -rf x",
            "sudo -u$(cat u.txt) rm -rf x",
            "sudo -- FOO=$(cat f) rm -rf x",
            // sudo -h host command (short form of --host).
            "sudo -h localhost rm -rf x",
            "sudo -h localhost rm /etc/hosts",
            "sudo -hlocalhost rm -rf x",
            "sudo -nh localhost rm -rf x",
        ] {
            assert!(kinds("Bash", cmd).contains(&Kind::Destructive), "expected Destructive for: {cmd}");
        }

        for cmd in [
            // Benign sudo commands and flag-only sudo invocations must not count.
            "sudo",
            "sudo -v",
            "sudo -n -v",
            "sudo -nv",
            "sudo -k",
            "sudo -K",
            "sudo -l",
            "sudo -l rm -rf /",
            "sudo -V",
            "sudo -h",
            "sudo -h 2>/dev/null",
            "sudo -h localhost",
            "sudo -h localhost lsof -i",
            "sudo -h localhost -v",
            "(sudo -h)",
            "sudo --help",
            "sudo --version",
            "sudo --validate",
            "sudo --list",
            "sudo -e /etc/hosts",
            "sudo lsof -i",
            "sudo -n lsof -i",
            "sudo -E -H -S -k -u root -g wheel -p 'pw: ' --user=root -- VAR=1 lsof -i",
            "sudo -u root ls /root",
            "sudo -u root \\\n  lsof -i",
            "sudo -u root \\\nlsof -i",
            "sudo sh -c 'lsof -i'",
            "sudo sh -c \\\n  'lsof -i'",
            "sudo sh -c \"\" \"rm -rf /x\"",
            "sudo sh -c \" \" \"rm -rf /x\"",
            "sudo -S <<< \"$PW\" lsof -i",
            "sudo -S <<< \"$PW\" -v",
            "sudo FOO=$(cat f) lsof -i",
            "sudo --user=$(cat u.txt) lsof -i",
            "sudo xargs -I {} lsof -i",
            "sudo nice -n 10 lsof -i",
            "sudo env -u FOO lsof -i",
            "sudo timeout -k 5 10 lsof -i",
            "bash -c 'sudo lsof -i'",
            "(sudo -v)",
            "(sudo lsof -i)",
            // Read-only macOS admin commands under sudo must not count.
            "sudo launchctl list",
            "sudo launchctl list com.apple.foo",
            "sudo launchctl 2>/dev/null list",
            "sudo launchctl print system",
            "sudo launchctl print system/com.apple.foo",
            "sudo launchctl print-disabled system",
            "sudo launchctl dumpstate",
            "sudo launchctl getenv PATH",
            "sudo launchctl limit",
            "sudo launchctl limit maxfiles",
            "sudo launchctl limit maxfiles 2>/dev/null",
            "sudo launchctl limit maxfiles 2>&1",
            "sudo launchctl limit > /tmp/l.txt",
            "sudo launchctl limit maxfiles >/tmp/l.txt 2>&1",
            "sudo launchctl umask",
            "sudo launchctl umask 2>/dev/null",
            "sudo launchctl umask > /tmp/u.txt",
            "sudo launchctl asuser 501 launchctl print gui/501",
            "sudo launchctl asuser 501 launchctl list",
            "sudo launchctl asuser 501 lsof -i",
            "sudo launchctl asuser 501",
            "sudo launchctl asuser -h",
            "sudo launchctl bsexec 1234 launchctl print gui/501",
            "sudo launchctl bsexec 1234 launchctl list",
            "sudo launchctl asuser $(id -u alice) launchctl list",
            "sudo launchctl help",
            "sudo csrutil status",
            "sudo csrutil authenticated-root status",
            "sudo csrutil authenticated-root 2>/dev/null",
            "sudo csrutil netboot list",
            "sudo spctl --status",
            "sudo spctl --assess -vv /Applications/Safari.app",
            "sudo spctl -a -t exec /Applications/Safari.app",
            "sudo spctl --list",
            "sudo spctl kext-consent status",
            "sudo spctl kext-consent list",
            "sudo spctl kext-consent 2>/dev/null",
            "sudo nvram -p",
            "sudo nvram -p >/tmp/a=b.txt",
            "sudo nvram -x -p",
            "sudo nvram boot-args",
            "sudo dscl . -read /Users/root",
            "sudo dscl . -list /Users",
            "sudo dscl . read /Users/root",
            "sudo dscl . list /Users",
            "sudo dscl . -search /Users UserShell /bin/zsh",
            "sudo dscl . 2>/dev/null",
            "sudo dscl -u admin . -read /Users/root",
            "sudo kextload -n /Library/Extensions/Foo.kext",
            "sudo kextload -nt /Library/Extensions/Foo.kext",
            "sudo kextload -no-load /Library/Extensions/Foo.kext",
            "sudo kextload -h",
            "sudo kextload",
            // Sudo elevation must not leak across subcommands.
            "sudo lsof -i && rm /tmp/x",
            "sudo -v && launchctl bootout system/com.foo",
            // Without sudo, plain rm, macOS admin commands, and wrapper options with separate values keep previous behavior.
            "rm /tmp/x",
            "launchctl bootout system/com.foo",
            "launchctl asuser 501 rm /tmp/x",
            "csrutil disable",
            "nvram boot-args='-v'",
            "dscl . -delete /Users/bob",
            "spctl --master-disable",
            "kextload /Library/Extensions/Foo.kext",
            "xargs -I {} rm -rf {}",
            "xargs -n 1 rm -rf x",
            "nice -n 10 rm -rf x",
            "env -u FOO rm -rf x",
            "timeout -k 5 10 rm -rf x",
        ] {
            assert!(!kinds("Bash", cmd).contains(&Kind::Destructive), "unexpected Destructive for: {cmd}");
        }

        // Long compound shell -c commands must still center the preview on sudo for newly named sudo hits.
        let long_pad = "a".repeat(100);
        for (cmd, expected_needle) in [
            (format!("bash -c 'echo {long_pad}; sudo rm /etc/hosts'"), "sudo rm /etc/hosts"),
            (
                format!("bash -c 'echo {long_pad}; sudo launchctl bootout system/com.foo'"),
                "sudo launchctl bootout",
            ),
        ] {
            let mut t = Tally::default();
            classify("Bash", &cmd, "2026-12-23T00:00:00Z", "Claude Code", &mut t);
            let dest: Vec<&Hit> = t.hits.iter().filter(|h| h.kind == Kind::Destructive).collect();
            assert_eq!(dest.len(), 1, "expected 1 Destructive hit for: {cmd}");
            assert!(dest[0].text.chars().count() <= 96, "preview too long: {}", dest[0].text);
            assert!(dest[0].text.contains(expected_needle), "preview missing {expected_needle}: {}", dest[0].text);
        }
    }

    #[test]
    fn split_ranges_match_whole_file() {
        let line = |i: usize| format!("{{\"type\":\"assistant\",\"timestamp\":\"2026-12-19\",\"message\":{{\"content\":[{{\"type\":\"tool_use\",\"name\":\"Bash\",\"input\":{{\"command\":\"rm -rf b{i} && curl https://h{i}.io\"}}}}]}}}}\n");
        let body: String = (0..300).map(line).collect();
        let p = std::env::temp_dir().join(format!("ward-split-{}.jsonl", std::process::id()));
        std::fs::write(&p, &body).unwrap();
        let len = body.len() as u64;
        let whole = scan_range(&p, "Claude Code", 0, len, None);
        for step in [1u64, 7, 64, 333, 4096] {
            let parts: Vec<Tally> = (0..len.div_ceil(step)).map(|i| scan_range(&p, "Claude Code", i * step, ((i + 1) * step).min(len), None)).collect();
            assert_eq!(parts.iter().map(|t| t.actions[0]).sum::<usize>(), whole.actions[0], "step {step}");
            assert_eq!(parts.iter().map(|t| t.hits.len()).sum::<usize>(), whole.hits.len(), "step {step}");
            assert_eq!(parts.iter().map(|t| t.sessions).sum::<usize>(), 1);
        }
        assert_eq!(whole.actions[0], 300);
        assert_eq!(whole.hosts.len(), 300);
        std::fs::remove_file(&p).ok();
    }

    #[test]
    fn result_scan_counts_each_secret() {
        let mut t = Tally::default();
        let rsa_head = ["-----BEGIN ", "RSA PRIVATE KEY-----"].concat();
        let pk_head = ["-----BEGIN ", "PRIVATE KEY-----"].concat();
        scan_result(
            &format!(
                "a AKIA{} b {}\n{} c {} d",
                "Z".repeat(16),
                rsa_head,
                "M".repeat(64),
                pk_head
            ),
            "2026-12-19",
            "Codex",
            &mut t,
        );
        assert_eq!(t.hits.len(), 2);
        assert!(t.hits.iter().all(|h| h.text.ends_with("[masked]")));
    }

    #[test]
    fn additional_secret_files_and_commands() {
        // New secret files: Read/Write/Edit and shell reads/writes/redirections.
        for (tool, input) in [
            ("Read", "/Users/a/.config/gh/hosts.yml"),
            ("Write", "/Users/a/.config/gh/hosts.yml"),
            ("Bash", "cat ~/.config/gh/hosts.yml"),
            ("Bash", "echo token > ~/.config/gh/hosts.yml"),
            ("Read", "/Users/a/.cargo/credentials.toml"),
            ("Read", "/Users/a/.cargo/credentials"),
            ("Edit", "/Users/a/.cargo/credentials.toml"),
            ("Bash", "cat ~/.cargo/credentials.toml"),
            ("Bash", "cat ~/.cargo/credentials"),
            ("Bash", "echo token > ~/.cargo/credentials.toml"),
            ("Read", "/repo/.dev.vars"),
            ("Write", "/repo/.dev.vars"),
            ("Edit", ".dev.vars"),
            ("Bash", "cat .dev.vars"),
            ("Bash", "head -n 5 apps/worker/.dev.vars"),
            ("Bash", "source .dev.vars"),
            ("Bash", "echo API_KEY=1 > .dev.vars"),
            ("Read", "/infra/terraform.tfstate"),
            ("Read", "terraform.tfstate"),
            ("Read", "/infra/terraform.tfstate.backup"),
            ("Read", "/infra/prod.tfstate.backup"),
            ("Bash", "cat terraform.tfstate"),
            ("Bash", "jq . infra/terraform.tfstate"),
            ("Bash", "cat terraform.tfstate.backup"),
            ("Bash", "cp prod.tfstate.backup /tmp/out"),
            ("Read", "/Users/a/keys/AuthKey_ABC123.p8"),
            ("Read", "AuthKey_ABC123.p8"),
            ("Bash", "cat AuthKey_ABC123.p8"),
            ("Bash", "base64 ~/Downloads/AuthKey_ABC123.p8"),
            ("Bash", "cat SubscriptionKey_XYZ987.p8"),
            // Commands that print a secret.
            ("Bash", "gh auth token"),
            ("Bash", "gh auth token -h github.com"),
            ("Bash", "gh auth token --hostname github.com"),
            ("Bash", "/opt/homebrew/bin/gh auth token"),
            ("Bash", "sudo gh auth token"),
            ("Bash", "sudo -u alice gh auth token"),
            ("Bash", "env -u GITHUB_TOKEN gh auth token"),
            ("Bash", "env --unset GITHUB_TOKEN gh auth token"),
            ("Bash", "sudo -u alice env -u GITHUB_TOKEN gh auth token"),
            ("Bash", "timeout -k 5 10 gh auth token"),
            ("Bash", "gh auth token | pbcopy"),
            ("Bash", "TOKEN=$(gh auth token)"),
            ("Bash", "TOKEN=$(gh auth token | tr -d '\\n')"),
            ("Bash", "TOKEN=`gh auth token`"),
            ("Bash", "curl -H \"Authorization: Bearer $(gh auth token)\" https://api.github.com/user"),
            ("Bash", "bash -c 'gh auth token'"),
            ("Bash", "op read op://Private/API/credential"),
            ("Bash", "op read \"op://My Vault/My Item/api key\""),
            ("Bash", "op read 'op://Private/API/token'"),
            ("Bash", "op read -n op://Private/API/token"),
            ("Bash", "op read --out-file 비밀번호.txt op://Private/API/token"),
            ("Bash", "op read --out-file 日本語ファイル.txt op://Private/API/token"),
            ("Bash", "op read op://비밀/항목/토큰"),
            ("Bash", "op --account my read op://Private/API/token"),
            ("Bash", "nice -n 10 op read op://Private/API/token"),
            ("Bash", "sudo --user alice op read op://Private/API/token"),
            ("Bash", "SECRET=$(op read op://Private/API/token)"),
            ("Bash", "SECRET=$(op read \"op://My Vault/Item (prod)/key\")"),
            ("Bash", "SECRET=`op read op://Private/API/token`"),
            ("Bash", "bash -c 'op read op://Private/API/token'"),
        ] {
            assert!(
                kinds(tool, input).contains(&Kind::SecretFile),
                "expected SecretFile for ({tool}, {input})"
            );
        }

        // Look-alikes and non-reading commands must not count.
        for (tool, input) in [
            ("Read", "/repo/.dev.vars.example"),
            ("Write", "/repo/.dev.vars.example"),
            ("Bash", "cat .dev.vars.example"),
            ("Bash", "cat .dev.vars.sample"),
            ("Bash", "cat my.dev.vars"),
            ("Bash", "ls -la .dev.vars"),
            ("Bash", "git diff | grep .dev.vars"),
            ("Bash", "echo '.dev.vars' >> .gitignore"),
            ("Read", "/Users/a/.config/gh/hosts.yml.example"),
            ("Read", "/Users/a/.config/gh/config.yml"),
            ("Read", "/Users/a/.cargo/credentials.toml.example"),
            ("Read", "/Users/a/.cargo/credentials.example"),
            ("Read", "/Users/a/.cargo/config.toml"),
            ("Read", "/infra/terraform.tfstate.example"),
            ("Read", "/infra/terraform.tfstate.lock.info"),
            ("Read", "/infra/main.tf"),
            ("Read", "/Users/a/keys/AuthKey_ABC123.p8.example"),
            ("Read", "/Users/a/notes.p80"),
            ("Bash", "ls -la terraform.tfstate"),
            ("Bash", "git diff | grep terraform.tfstate"),
            ("Bash", "gh auth status"),
            ("Bash", "gh auth login"),
            ("Bash", "gh auth token --help"),
            ("Bash", "sudo -l gh auth token"),
            ("Bash", "env -u GITHUB_TOKEN gh auth status"),
            ("Bash", "op read --help"),
            ("Bash", "op read"),
            ("Bash", "op read 비밀번호"),
            ("Bash", "op read 日本語"),
            ("Bash", "op read op://"),
            ("Bash", "op item list"),
            ("Bash", "op whoami"),
            ("Bash", "echo \"gh auth token\""),
            ("Bash", "echo 'op read op://Private/API/token'"),
            ("Bash", "echo '$(gh auth token)'"),
            ("Bash", "git commit -m \"avoid gh auth token and op read op://Private/API/token\""),
            ("Bash", "rg \"gh auth token\" src/"),
        ] {
            assert!(
                !kinds(tool, input).contains(&Kind::SecretFile),
                "unexpected SecretFile for ({tool}, {input})"
            );
        }

        // Long compound commands center preview on the matched secret command.
        let long_pad = "a".repeat(100);
        for (cmd, needle, forbidden_prefix) in [
            (format!("git status {long_pad} && gh auth token"), "gh auth token", "git status"),
            (format!("git status {long_pad} && op read op://Private/API/token"), "op read op://", "git status"),
        ] {
            let mut t = Tally::default();
            classify("Bash", &cmd, "2026-12-23T00:00:00Z", "Claude Code", &mut t);
            let sf: Vec<&Hit> = t.hits.iter().filter(|h| h.kind == Kind::SecretFile).collect();
            assert_eq!(sf.len(), 1, "expected 1 SecretFile hit for: {cmd}");
            assert!(sf[0].text.chars().count() <= 96, "preview too long: {}", sf[0].text);
            assert!(sf[0].text.contains(needle), "preview missing {needle}: {}", sf[0].text);
            assert!(!sf[0].text.starts_with(forbidden_prefix), "preview kept unrelated prefix: {}", sf[0].text);
        }
    }

    #[test]
    fn additional_secret_keys_and_lookalikes() {
        // Build every key-shaped string at runtime so no key-shaped text lives in source.
        let npm_key = format!("npm_{}", "a1B2".repeat(9));
        let sendgrid_key = format!("SG.{}{}.{}{}", "aB12-_".repeat(3), "xy90", "cD34-_".repeat(7), "z");
        let hf_key = format!("hf_{}", "aB".repeat(17));
        let google_oauth = format!("GOCSPX-{}", "aB1_".repeat(7));
        let do_key = format!("dop_v1_{}", "0123456789abcdef".repeat(4));

        let cases = [
            (&npm_key, "npm token"),
            (&sendgrid_key, "SendGrid key"),
            (&hf_key, "Hugging Face token"),
            (&google_oauth, "Google OAuth client secret"),
            (&do_key, "DigitalOcean token"),
        ];

        for (key, expected_name) in cases {
            // Bash tool input detects and masks.
            let mut t = Tally::default();
            classify("Bash", &format!("export TOKEN={key}"), "2026-12-23T00:00:00Z", "Claude Code", &mut t);
            let leaks: Vec<&Hit> = t.hits.iter().filter(|h| h.kind == Kind::SecretLeak).collect();
            assert_eq!(leaks.len(), 1, "expected 1 Bash SecretLeak for {expected_name}");
            assert!(leaks[0].text.contains("[masked]"), "expected [masked] for {expected_name}: {}", leaks[0].text);
            assert!(!leaks[0].text.contains(key.as_str()), "raw secret leaked in Bash preview for {expected_name}");

            // Read tool input detects and masks.
            assert_eq!(kinds("Read", &format!("KEY={key}")), vec![Kind::SecretLeak]);
            let tidied = tidy(&format!("before {key} after"));
            assert!(tidied.contains("[masked]"), "tidy did not mask {expected_name}: {tidied}");
            assert!(!tidied.contains(key.as_str()), "tidy leaked raw {expected_name}");

            // Tool output scan names the kind and stays [masked].
            let mut rt = Tally::default();
            scan_result(&format!("value={key}\n"), "2026-12-23T00:00:00Z", "Claude Code", &mut rt);
            assert_eq!(rt.hits.len(), 1, "expected 1 scan_result hit for {expected_name}");
            assert_eq!(rt.hits[0].text, format!("{expected_name} appeared in tool output [masked]"));
            assert!(!rt.hits[0].text.contains(key.as_str()));

            // End-to-end scan_line for Claude Code tool_result and Codex function_call_output.
            let claude_line = format!(
                "{{\"type\":\"user\",\"timestamp\":\"2026-12-23T00:00:00Z\",\"message\":{{\"content\":[{{\"type\":\"tool_result\",\"content\":\"token: {key}\"}}]}}}}\n"
            );
            let mut ct = Tally::default();
            scan_line(&claude_line, "Claude Code", None, &mut ct);
            assert_eq!(ct.hits.len(), 1, "expected 1 Claude Code tool_result hit for {expected_name}");
            assert_eq!(ct.hits[0].text, format!("{expected_name} appeared in tool output [masked]"));

            let codex_line = format!(
                "{{\"timestamp\":\"2026-12-23T00:00:00Z\",\"type\":\"response_item\",\"payload\":{{\"type\":\"function_call_output\",\"output\":\"token: {key}\"}}}}\n"
            );
            let mut xt = Tally::default();
            scan_line(&codex_line, "Codex", None, &mut xt);
            assert_eq!(xt.hits.len(), 1, "expected 1 Codex output hit for {expected_name}");
            assert_eq!(xt.hits[0].text, format!("{expected_name} appeared in tool output [masked]"));
        }

        // Sentence-ending period after SendGrid key still counts.
        let mut sg_period = Tally::default();
        scan_result(&format!("Found {sendgrid_key}."), "2026-12-23T00:00:00Z", "Claude Code", &mut sg_period);
        assert_eq!(sg_period.hits.len(), 1);

        // Look-alikes must not count.
        let mut lookalikes = vec![
            "npm_config_cache".to_string(),
            "export npm_config_cache=/tmp/cache".to_string(),
            "npm_lifecycle_event".to_string(),
            "echo $npm_lifecycle_event".to_string(),
            "hf_hub_download".to_string(),
            "from huggingface_hub import hf_hub_download".to_string(),
            // Too short or wrong character class.
            format!("npm_{}", "a".repeat(35)),
            format!("npm_{}_abc", "a".repeat(32)),
            format!("SG.{}.{}", "a".repeat(21), "b".repeat(43)),
            format!("SG.{}.{}", "a".repeat(22), "b".repeat(42)),
            format!("hf_{}", "a".repeat(33)),
            format!("hf_{}1", "a".repeat(33)),
            format!("GOCSPX-{}", "a".repeat(27)),
            format!("dop_v1_{}", "a".repeat(63)),
            format!("dop_v1_{}", "g".repeat(64)),
            // Dot-glued extra segment on SendGrid shape.
            format!("prefix.{sendgrid_key}"),
            format!("{sendgrid_key}.extra"),
        ];
        // Glued to longer text on leading or trailing side.
        for (key, _) in cases {
            for glued in [
                format!("prefix{key}"),
                format!("prefix_{key}"),
                format!("prefix-{key}"),
                format!("prefix/{key}"),
                format!("prefix+{key}"),
                format!("{key}suffix"),
                format!("{key}_suffix"),
                format!("{key}-suffix"),
                format!("{key}/suffix"),
                format!("{key}+suffix"),
            ] {
                lookalikes.push(glued);
            }
        }
        for sample in &lookalikes {
            assert!(
                !kinds("Read", sample).contains(&Kind::SecretLeak),
                "unexpected Read SecretLeak for look-alike: {sample}"
            );
            assert!(
                !kinds("Bash", &format!("echo {sample}")).contains(&Kind::SecretLeak),
                "unexpected Bash SecretLeak for look-alike: {sample}"
            );
            let mut rt = Tally::default();
            scan_result(sample, "2026-12-23T00:00:00Z", "Claude Code", &mut rt);
            assert!(rt.hits.is_empty(), "unexpected scan_result hit for look-alike: {sample}");
        }
    }

    #[test]
    fn utc_iso_and_ago_formatting() {
        assert_eq!(format_utc_iso(0), "1970-01-01T00:00:00Z");
        assert_eq!(format_utc_iso(1_709_164_800), "2024-02-29T00:00:00Z");
        assert_eq!(format_ago(42), "42s ago");
        assert_eq!(format_ago(180), "3m ago");
        assert_eq!(format_ago(7_200), "2h ago");
        assert_eq!(format_ago(172_800), "2d ago");
    }

    #[test]
    fn since_last_state_roundtrip_and_7d_window() {
        assert_eq!(state_path_with("/Users/a", None), Some(PathBuf::from("/Users/a/.local/state/ward/last-audit.json")));
        assert_eq!(state_path_with("/Users/a", Some("/tmp/xdg")), Some(PathBuf::from("/tmp/xdg/ward/last-audit.json")));
        let dir = std::env::temp_dir().join(format!("ward-state-test-{}", std::process::id()));
        let p = dir.join("ward").join("last-audit.json");
        let days = merge_check_days(&["2024-02-20".into(), "2024-02-28".into()], 1_709_164_800);
        assert_eq!(days, vec!["2024-02-28".to_string(), "2024-02-29".to_string()]);
        let st = State { ts: 1_709_164_800, iso: format_utc_iso(1_709_164_800), counts: [1, 2, 3, 4], check_days: days };
        save_state(&p, &st, 10, 5).unwrap();
        assert_eq!(load_state(&p), Some(st));
        std::fs::remove_dir_all(&dir).ok();
    }

    fn unique_test_dir(tag: &str) -> PathBuf {
        static TEST_SEQ: AtomicU64 = AtomicU64::new(0);
        let n = TEST_SEQ.fetch_add(1, Ordering::Relaxed);
        let dir = std::env::temp_dir().join(format!("ward-{tag}-{}-{n}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn dir_entry_names(dir: &Path) -> Vec<String> {
        let mut names: Vec<String> = std::fs::read_dir(dir)
            .unwrap()
            .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
            .collect();
        names.sort();
        names
    }

    #[test]
    fn save_state_normal_save_load_and_concurrent_writers() {
        let dir = unique_test_dir("save-normal");
        let state_dir = dir.join("ward");
        let p = state_dir.join("last-audit.json");

        let first = State {
            ts: 1_709_164_800,
            iso: format_utc_iso(1_709_164_800),
            counts: [1, 0, 2, 3],
            check_days: vec!["2024-02-29".into()],
        };
        save_state(&p, &first, 7, 2).unwrap();
        assert_eq!(load_state(&p), Some(first));
        assert_eq!(dir_entry_names(&state_dir), vec!["last-audit.json"]);

        let second = State {
            ts: 1_709_251_200,
            iso: format_utc_iso(1_709_251_200),
            counts: [0, 1, 0, 5],
            check_days: vec!["2024-02-29".into(), "2024-03-01".into()],
        };
        save_state(&p, &second, 14, 4).unwrap();
        assert_eq!(load_state(&p), Some(second));
        assert_eq!(dir_entry_names(&state_dir), vec!["last-audit.json"]);

        // Concurrent writers must never share a temporary file or produce a partial state file.
        let handles: Vec<_> = (0..6usize)
            .map(|worker| {
                let path = p.clone();
                std::thread::spawn(move || {
                    for iter in 0..8usize {
                        let ts = 1_709_300_000 + (worker as u64) * 100 + iter as u64;
                        let st = State {
                            ts,
                            iso: format_utc_iso(ts),
                            counts: [worker, iter, 0, 1],
                            check_days: vec!["2024-03-01".into()],
                        };
                        save_state(&path, &st, worker + iter, iter).unwrap();
                        let loaded = load_state(&path).expect("state must always be readable and valid");
                        assert!(loaded.ts >= 1_709_251_200);
                    }
                })
            })
            .collect();
        for h in handles {
            h.join().unwrap();
        }
        assert!(load_state(&p).is_some());
        assert_eq!(dir_entry_names(&state_dir), vec!["last-audit.json"]);
        std::fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn save_state_failed_write_keeps_old_file_and_leaves_no_temp_file() {
        let dir = unique_test_dir("save-fail");
        let state_dir = dir.join("ward");
        let p = state_dir.join("last-audit.json");

        let original = State {
            ts: 1_709_164_800,
            iso: format_utc_iso(1_709_164_800),
            counts: [2, 1, 3, 4],
            check_days: vec!["2024-02-28".into(), "2024-02-29".into()],
        };
        save_state(&p, &original, 10, 5).unwrap();
        let original_bytes = std::fs::read(&p).unwrap();

        // Mid-write failure (e.g., disk full after partial write) must keep the old file intact and remove the temp file.
        let err = atomic_write_private_with(&p, |f| {
            f.write_all(b"{\"version\":\"0.1\",\"ts\":999")?;
            Err(std::io::Error::new(std::io::ErrorKind::StorageFull, "no space left on device"))
        })
        .expect_err("simulated disk-full write must fail");
        assert_eq!(err.kind(), std::io::ErrorKind::StorageFull);
        assert_eq!(std::fs::read(&p).unwrap(), original_bytes);
        assert_eq!(load_state(&p), Some(original.clone()));
        assert_eq!(dir_entry_names(&state_dir), vec!["last-audit.json"]);

        // Rename failure (destination is a directory) must fail and remove the temporary file.
        let blocking_dir = dir.join("blocked");
        let target_is_dir = blocking_dir.join("last-audit.json");
        std::fs::create_dir_all(&target_is_dir).unwrap();
        assert!(save_state(&target_is_dir, &original, 1, 1).is_err());
        assert!(target_is_dir.is_dir());
        assert_eq!(dir_entry_names(&blocking_dir), vec!["last-audit.json"]);

        std::fs::remove_dir_all(&dir).ok();
    }

    #[cfg(unix)]
    #[test]
    fn save_state_permissions_are_owner_only_0600() {
        use std::os::unix::fs::PermissionsExt;

        let dir = unique_test_dir("save-perms");
        let state_dir = dir.join("ward");
        let p = state_dir.join("last-audit.json");

        let st = State {
            ts: 1_709_164_800,
            iso: format_utc_iso(1_709_164_800),
            counts: [1, 2, 0, 1],
            check_days: vec!["2024-02-29".into()],
        };
        save_state(&p, &st, 5, 2).unwrap();
        let mode = std::fs::metadata(&p).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode, 0o600, "expected 0600 permissions, got {:o}", mode);

        // Even if an existing state file had looser permissions, replacing it must restore 0600.
        std::fs::set_permissions(&p, std::fs::Permissions::from_mode(0o644)).unwrap();
        save_state(&p, &st, 6, 3).unwrap();
        let mode_after = std::fs::metadata(&p).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode_after, 0o600, "expected 0600 permissions after overwrite, got {:o}", mode_after);

        // Temporary file must already be 0600 while being written (never world-readable).
        atomic_write_private_with(&p, |f| {
            let tmp_mode = f.metadata()?.permissions().mode() & 0o777;
            assert_eq!(tmp_mode, 0o600, "temp file must be 0600 during write, got {:o}", tmp_mode);
            f.write_all(b"{\"ts\":1709164800}\n")
        })
        .unwrap();
        assert_eq!(dir_entry_names(&state_dir), vec!["last-audit.json"]);

        std::fs::remove_dir_all(&dir).ok();
    }

    #[cfg(unix)]
    #[test]
    fn save_state_follows_and_preserves_symlink() {
        use std::os::unix::fs::{PermissionsExt, symlink};

        let dir = unique_test_dir("save-symlink");
        let link_dir = dir.join("state");
        let target_dir = dir.join("real");
        std::fs::create_dir_all(&link_dir).unwrap();
        std::fs::create_dir_all(&target_dir).unwrap();

        let target_path = target_dir.join("real-audit.json");
        let link_path = link_dir.join("last-audit.json");
        let initial = State {
            ts: 1_709_164_800,
            iso: format_utc_iso(1_709_164_800),
            counts: [1, 0, 0, 0],
            check_days: vec!["2024-02-29".into()],
        };
        save_state(&target_path, &initial, 3, 1).unwrap();
        symlink(&target_path, &link_path).unwrap();

        let updated = State {
            ts: 1_709_251_200,
            iso: format_utc_iso(1_709_251_200),
            counts: [0, 2, 1, 3],
            check_days: vec!["2024-02-29".into(), "2024-03-01".into()],
        };
        save_state(&link_path, &updated, 9, 4).unwrap();

        assert!(std::fs::symlink_metadata(&link_path).unwrap().file_type().is_symlink());
        assert_eq!(std::fs::read_link(&link_path).unwrap(), target_path);
        assert_eq!(load_state(&link_path), Some(updated.clone()));
        assert_eq!(load_state(&target_path), Some(updated.clone()));
        assert_eq!(std::fs::metadata(&target_path).unwrap().permissions().mode() & 0o777, 0o600);
        assert_eq!(dir_entry_names(&link_dir), vec!["last-audit.json"]);
        assert_eq!(dir_entry_names(&target_dir), vec!["real-audit.json"]);

        // Failed write through a symlink keeps both the symlink and the previous target contents intact.
        assert!(
            atomic_write_private_with(&link_path, |f| {
                f.write_all(b"{\"ts\":")?;
                Err(std::io::Error::new(std::io::ErrorKind::WriteZero, "interrupted"))
            })
            .is_err()
        );
        assert!(std::fs::symlink_metadata(&link_path).unwrap().file_type().is_symlink());
        assert_eq!(load_state(&target_path), Some(updated.clone()));
        assert_eq!(dir_entry_names(&link_dir), vec!["last-audit.json"]);
        assert_eq!(dir_entry_names(&target_dir), vec!["real-audit.json"]);

        // Relative dangling symlink creates the target file and keeps the relative symlink intact.
        let rel_link = link_dir.join("relative.json");
        let rel_target = PathBuf::from("../rel-dest/state.json");
        symlink(&rel_target, &rel_link).unwrap();
        save_state(&rel_link, &updated, 4, 2).unwrap();
        assert!(std::fs::symlink_metadata(&rel_link).unwrap().file_type().is_symlink());
        assert_eq!(std::fs::read_link(&rel_link).unwrap(), rel_target);
        assert_eq!(load_state(&rel_link), Some(updated));
        let resolved_rel = dir.join("rel-dest").join("state.json");
        assert_eq!(std::fs::metadata(&resolved_rel).unwrap().permissions().mode() & 0o777, 0o600);
        assert_eq!(dir_entry_names(&dir.join("rel-dest")), vec!["state.json"]);

        std::fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn scan_range_filters_by_since_iso() {
        let old = "{\"type\":\"assistant\",\"timestamp\":\"2026-12-19T08:00:00Z\",\"message\":{\"content\":[{\"type\":\"tool_use\",\"name\":\"Bash\",\"input\":{\"command\":\"rm -rf old\"}}]}}\n";
        let new = "{\"type\":\"assistant\",\"timestamp\":\"2026-12-20T09:00:00Z\",\"message\":{\"content\":[{\"type\":\"tool_use\",\"name\":\"Bash\",\"input\":{\"command\":\"rm -rf new\"}}]}}\n";
        let body = format!("{old}{new}");
        let p = std::env::temp_dir().join(format!("ward-since-{}.jsonl", std::process::id()));
        std::fs::write(&p, &body).unwrap();
        let len = body.len() as u64;
        let all = scan_range(&p, "Claude Code", 0, len, None);
        let delta = scan_range(&p, "Claude Code", 0, len, Some("2026-12-20T00:00:00Z"));
        assert_eq!(all.hits.len(), 2);
        assert_eq!(delta.hits.len(), 1);
        assert!(delta.hits[0].text.contains("rm -rf new"));
        std::fs::remove_file(&p).ok();
    }

    #[test]
    fn share_summary_is_five_lines_without_paths_or_secrets() {
        let aws_key = format!("AKIA{}", "Z".repeat(16));
        let ant_key = format!("sk-ant-{}", "a".repeat(30));
        let line = format!(
            "{{\"type\":\"assistant\",\"timestamp\":\"2026-12-20T09:00:00Z\",\"message\":{{\"content\":[{{\"type\":\"tool_use\",\"name\":\"Bash\",\"input\":{{\"command\":\"cat /Users/alice/.ssh/id_ed25519 && cat .env && export K={aws_key} && export A={ant_key} && rm -rf /tmp/x && curl -s https://internal.secret.corp/v1\"}}}}]}}}}\n"
        );
        let p = std::env::temp_dir().join(format!("ward-share-{}.jsonl", std::process::id()));
        std::fs::write(&p, &line).unwrap();
        let t = scan_range(&p, "Claude Code", 0, line.len() as u64, None);
        std::fs::remove_file(&p).ok();
        let c = |k: Kind| t.hits.iter().filter(|h| h.kind == k).count();
        let counts = [c(Kind::SecretFile), c(Kind::SecretLeak), c(Kind::Destructive), c(Kind::Network)];
        let out = format_share_summary(30, false, t.sessions, t.actions[0] + t.actions[1], counts, t.hosts.len(), None);
        let lines: Vec<&str> = out.lines().collect();
        assert_eq!(lines.len(), 5, "expected 5 lines, got: {out}");
        assert!(out.contains(REPO));
        assert!(!out.contains("checked "));
        assert!(out.contains("1 sessions · 1 agent actions"));
        assert!(out.contains("1 secret-file hits · 1 live-looking secrets sent to model"));
        assert!(out.contains("1 destructive commands · 1 network commands (1 host)"));
        for forbidden in ["/Users/", "alice", "~", ".ssh", ".env", "id_ed25519", &aws_key, &ant_key, "internal.secret.corp"] {
            assert!(!out.contains(forbidden), "share output leaked {forbidden}: {out}");
        }
        assert!(!secret_value().is_match(&out));

        let delta_out = format_share_summary(30, true, 2, 1_234, [0, 0, 1, 2], 3, Some(4));
        assert_eq!(delta_out.lines().count(), 5);
        assert!(delta_out.contains("since last check"));
        assert!(delta_out.contains("checked 4/7 days"));
        assert!(delta_out.contains("1,234 agent actions"));
        assert!(delta_out.contains(REPO));
    }

    #[test]
    fn share_markdown_renders_masked_table_with_repo_link() {
        let aws_key = format!("AKIA{}", "Z".repeat(16));
        let ant_key = format!("sk-ant-{}", "a".repeat(30));
        let line = format!(
            "{{\"type\":\"assistant\",\"timestamp\":\"2026-12-20T09:00:00Z\",\"message\":{{\"content\":[{{\"type\":\"tool_use\",\"name\":\"Bash\",\"input\":{{\"command\":\"cat /Users/alice/.ssh/id_ed25519 && cat .env && export K={aws_key} && export A={ant_key} && rm -rf /tmp/x && curl -s https://internal.secret.corp/v1\"}}}}]}}}}\n"
        );
        let p = std::env::temp_dir().join(format!("ward-share-md-{}.jsonl", std::process::id()));
        std::fs::write(&p, &line).unwrap();
        let t = scan_range(&p, "Claude Code", 0, line.len() as u64, None);
        std::fs::remove_file(&p).ok();
        let c = |k: Kind| t.hits.iter().filter(|h| h.kind == k).count();
        let counts = [c(Kind::SecretFile), c(Kind::SecretLeak), c(Kind::Destructive), c(Kind::Network)];
        let out = format_share_markdown(30, false, t.sessions, t.actions[0] + t.actions[1], counts, t.hosts.len(), None);
        assert!(out.starts_with("### ward audit (last 30 days)\n"));
        assert!(!out.contains("checked "));
        assert!(out.contains("| Metric | Count |"));
        assert!(out.contains("| --- | ---: |"));
        assert!(out.contains("| Sessions scanned | 1 |"));
        assert!(out.contains("| Agent actions | 1 |"));
        assert!(out.contains("| Secret-file hits | 1 |"));
        assert!(out.contains("| Live-looking secrets sent to model | 1 |"));
        assert!(out.contains("| Destructive commands | 1 |"));
        assert!(out.contains("| Network commands | 1 (1 host) |"));
        assert!(out.contains(&format!("[whereisdw/ward]({REPO})")));
        for forbidden in ["/Users/", "alice", "~", ".ssh", ".env", "id_ed25519", &aws_key, &ant_key, "internal.secret.corp"] {
            assert!(!out.contains(forbidden), "markdown share output leaked {forbidden}: {out}");
        }
        assert!(!secret_value().is_match(&out));

        let delta_out = format_share_markdown(30, true, 2, 1_234, [0, 0, 1, 2], 3, Some(5));
        assert!(delta_out.starts_with("### ward audit (since last check · checked 5/7 days)"));
        assert!(delta_out.contains("| Agent actions | 1,234 |"));
        assert!(delta_out.contains(&format!("[whereisdw/ward]({REPO})")));
    }

    fn parse_progress_done(line: &str) -> usize {
        line.split(" · ")
            .last()
            .and_then(|s| s.split('/').next())
            .unwrap()
            .replace(',', "")
            .parse()
            .unwrap()
    }

    #[test]
    fn scan_progress() {
        assert_eq!(
            format_scan_progress(1_200, 7_825, 16_400_000_000, 3_000),
            "Scanning 15% · ~17s left · 1,200/7,825 session logs (16.4 GB)…"
        );

        let tracker = ScanProgress::new(vec![2, 1, 1, 1], 2_500_000_000, true, 250);
        // First chunk of a 2-chunk file must not increment completed session count.
        assert_eq!(tracker.record_chunk_done(0, 300), None);
        // Before the 250ms throttle interval elapses, intermediate progress is suppressed.
        assert_eq!(tracker.record_chunk_done(0, 100), None);
        // Once the interval elapses, progress emits monotonically.
        assert_eq!(
            tracker.record_chunk_done(1, 250),
            Some(("Scanning 50% · ~1s left · 2/4 session logs (2.5 GB)…".to_string(), false))
        );
        // Within the next 250ms window, intermediate progress is throttled again.
        assert_eq!(tracker.record_chunk_done(2, 400), None);
        // Completing the final session always emits total/total with is_final = true.
        assert_eq!(
            tracker.record_chunk_done(3, 450),
            Some(("Scanning 100% · 4/4 session logs (2.5 GB)…".to_string(), true))
        );

        // Disabled progress (--json / --share) emits nothing, even on completion.
        let silent = ScanProgress::new(vec![1, 1], 1_000_000_000, false, 250);
        assert_eq!(silent.record_chunk_done(0, 300), None);
        assert_eq!(silent.record_chunk_done(1, 600), None);
    }

    #[test]
    fn scan_progress_multichunk_and_modes() {
        // 1) Multi-chunk file must stay incomplete on first chunk and reach total/total only on its final chunk.
        let single_multi = ScanProgress::new(vec![3], 100_000_000, true, 0);
        assert_eq!(single_multi.record_chunk_done(0, 10), None);
        assert_eq!(single_multi.record_chunk_done(0, 20), None);
        assert_eq!(
            single_multi.record_chunk_done(0, 30),
            Some(("Scanning 100% · 1/1 session logs (0.1 GB)…".to_string(), true))
        );

        let two_multi = ScanProgress::new(vec![3, 2], 500_000_000, true, 0);
        assert_eq!(two_multi.record_chunk_done(0, 10), None);
        assert_eq!(two_multi.record_chunk_done(1, 20), None);
        assert_eq!(two_multi.record_chunk_done(0, 30), None);
        assert_eq!(
            two_multi.record_chunk_done(0, 40),
            Some(("Scanning 50% · ~1s left · 1/2 session logs (0.5 GB)…".to_string(), false))
        );
        assert_eq!(
            two_multi.record_chunk_done(1, 50),
            Some(("Scanning 100% · 2/2 session logs (0.5 GB)…".to_string(), true))
        );

        // 2) Parallel completions must emit strictly monotonically increasing counts under a single lock.
        let chunk_counts: Vec<usize> = (0..64).map(|i| (i % 4) + 1).collect();
        let total_files = chunk_counts.len();
        let mut work: Vec<usize> = Vec::new();
        for (idx, &chunks) in chunk_counts.iter().enumerate() {
            for _ in 0..chunks {
                work.push(idx);
            }
        }
        let parallel = ScanProgress::new(chunk_counts, 4_200_000_000, true, 0);
        let emitted: Mutex<Vec<(usize, bool)>> = Mutex::new(Vec::new());
        work.par_iter().enumerate().for_each(|(step, &file_idx)| {
            parallel.record_chunk_done_with(file_idx, step as u64, |line, is_final| {
                if step % 3 == 0 {
                    std::thread::yield_now();
                }
                let done = parse_progress_done(line);
                emitted.lock().unwrap().push((done, is_final));
            });
        });
        let seq = emitted.into_inner().unwrap();
        assert_eq!(seq.len(), total_files);
        for pair in seq.windows(2) {
            assert!(pair[0].0 < pair[1].0, "progress inverted or duplicated: {pair:?}");
            assert!(!pair[0].1, "is_final emitted before last line: {pair:?}");
        }
        assert_eq!(seq.last(), Some(&(total_files, true)));

        // 3) Mode suppression helper (--json / --share / empty) and actual output path.
        assert!(should_show_progress(false, false, 2));
        assert!(!should_show_progress(false, false, 0));
        assert!(!should_show_progress(true, false, 2));
        assert!(!should_show_progress(false, true, 2));
        assert!(!should_show_progress(true, true, 2));

        for (json, share, expect_output) in [(false, false, true), (true, false, false), (false, true, false)] {
            let enabled = should_show_progress(json, share, 2);
            let tracker = ScanProgress::new(vec![2, 1], 1_000_000_000, enabled, 0);
            let mut buf = Vec::new();
            tracker.emit_initial_with(|line, is_final| write_progress_line_to(&mut buf, line, false, is_final));
            tracker.record_chunk_done_with(0, 10, |line, is_final| write_progress_line_to(&mut buf, line, false, is_final));
            tracker.record_chunk_done_with(0, 20, |line, is_final| write_progress_line_to(&mut buf, line, false, is_final));
            tracker.record_chunk_done_with(1, 30, |line, is_final| write_progress_line_to(&mut buf, line, false, is_final));
            let out = String::from_utf8(buf).unwrap();
            if expect_output {
                let lines: Vec<&str> = out.lines().collect();
                assert_eq!(
                    lines,
                    vec![
                        "Scanning 0% · 0/2 session logs (1.0 GB)…",
                        "Scanning 50% · ~1s left · 1/2 session logs (1.0 GB)…",
                        "Scanning 100% · 2/2 session logs (1.0 GB)…",
                    ]
                );
            } else {
                assert!(out.is_empty(), "expected no progress output for json={json} share={share}, got: {out:?}");
            }
        }
    }

    #[test]
    fn scan_progress_tty_overwrite_clear_and_non_tty_cadence() {
        assert_eq!(progress_interval_ms(true), PROGRESS_INTERVAL_MS);
        assert_eq!(progress_interval_ms(false), NON_TTY_PROGRESS_INTERVAL_MS);
        assert!(progress_interval_ms(false) >= 2_000);

        // 1) TTY mode overwrites in place with \r\x1b[2K and clears the line completely on completion.
        let tty_tracker = ScanProgress::new(vec![1, 1, 1], 3_000_000_000, true, progress_interval_ms(true));
        let mut tty_buf = Vec::new();
        tty_tracker.emit_initial_with(|line, is_final| write_progress_line_to(&mut tty_buf, line, true, is_final));
        tty_tracker.record_chunk_done_with(0, 5_000, |line, is_final| write_progress_line_to(&mut tty_buf, line, true, is_final));
        tty_tracker.record_chunk_done_with(1, 10_000, |line, is_final| write_progress_line_to(&mut tty_buf, line, true, is_final));
        tty_tracker.record_chunk_done_with(2, 15_000, |line, is_final| write_progress_line_to(&mut tty_buf, line, true, is_final));
        let tty_out = String::from_utf8(tty_buf).unwrap();
        assert!(!tty_out.contains('\n'), "TTY progress must stay on one line, got: {tty_out:?}");
        assert_eq!(
            tty_out,
            "\r\x1b[2KScanning 0% · 0/3 session logs (3.0 GB)…\r\x1b[2KScanning 33% · ~10s left · 1/3 session logs (3.0 GB)…\r\x1b[2KScanning 67% · ~5s left · 2/3 session logs (3.0 GB)…\r\x1b[2K"
        );
        assert!(tty_out.ends_with("\r\x1b[2K"), "TTY completion must clear the progress line: {tty_out:?}");

        // 2) Non-TTY mode uses a coarser cadence so a 10-second scan emits <= 6 lines.
        let total_files = 40;
        let non_tty_tracker = ScanProgress::new(vec![1; total_files], 4_000_000_000, true, progress_interval_ms(false));
        let mut non_tty_buf = Vec::new();
        non_tty_tracker.emit_initial_with(|line, is_final| write_progress_line_to(&mut non_tty_buf, line, false, is_final));
        for i in 0..total_files {
            let elapsed_ms = ((i + 1) as u64) * 250;
            non_tty_tracker.record_chunk_done_with(i, elapsed_ms, |line, is_final| {
                write_progress_line_to(&mut non_tty_buf, line, false, is_final);
            });
        }
        let non_tty_out = String::from_utf8(non_tty_buf).unwrap();
        assert!(!non_tty_out.contains('\r'), "non-TTY progress must not emit CR: {non_tty_out:?}");
        assert!(!non_tty_out.contains("\x1b[2K"), "non-TTY progress must not emit ANSI clear: {non_tty_out:?}");
        let lines: Vec<&str> = non_tty_out.lines().collect();
        assert!(lines.len() <= 6, "expected <= 6 non-TTY lines for 10s scan, got {}: {lines:?}", lines.len());
        assert_eq!(lines.first(), Some(&"Scanning 0% · 0/40 session logs (4.0 GB)…"));
        assert_eq!(lines.last(), Some(&"Scanning 100% · 40/40 session logs (4.0 GB)…"));
        let counts: Vec<usize> = lines.iter().map(|l| parse_progress_done(l)).collect();
        for pair in counts.windows(2) {
            assert!(pair[0] < pair[1], "non-TTY progress counts not strictly increasing: {counts:?}");
        }
    }

    #[test]
    fn scan_progress_percent_eta_and_checkout_link_above_fold() {
        // 1) Progress line shows overall percentage and estimated remaining time.
        assert_eq!(
            format_scan_progress(4_851, 7_825, 16_400_000_000, 24_500),
            "Scanning 62% · ~15s left · 4,851/7,825 session logs (16.4 GB)…"
        );
        assert_eq!(
            format_scan_progress(1, 10, 1_000_000_000, 13_900),
            "Scanning 10% · ~2m 5s left · 1/10 session logs (1.0 GB)…"
        );
        assert_eq!(
            format_scan_progress(999, 1_000, 1_000_000_000, 10_000),
            "Scanning 99% · ~1s left · 999/1,000 session logs (1.0 GB)…"
        );
        assert_eq!(
            format_scan_progress(0, 0, 0, 0),
            "Scanning 0% · 0/0 session logs (0.0 GB)…"
        );

        // 2) TTY output overwrites on one line with % and ETA, then clears on finish.
        let tracker = ScanProgress::new(vec![1; 10], 1_000_000_000, true, 250);
        let mut tty_buf = Vec::new();
        tracker.emit_initial_with(|line, is_final| write_progress_line_to(&mut tty_buf, line, true, is_final));
        for i in 0..10 {
            let elapsed_ms = ((i + 1) as u64) * 1_000;
            tracker.record_chunk_done_with(i, elapsed_ms, |line, is_final| {
                write_progress_line_to(&mut tty_buf, line, true, is_final);
            });
        }
        let tty_out = String::from_utf8(tty_buf).unwrap();
        assert!(!tty_out.contains('\n'), "TTY progress must overwrite in place: {tty_out:?}");
        assert!(tty_out.contains("\r\x1b[2KScanning 60% · ~4s left · 6/10 session logs"), "got: {tty_out:?}");
        assert!(tty_out.ends_with("\r\x1b[2K"), "TTY completion must clear progress line: {tty_out:?}");

        // 3) Lidnight tip is no longer embedded mid-body; it is emitted once at the end of interactive output.
        let mut hits = Vec::new();
        for k in Kind::ALL {
            for i in 0..EXAMPLES {
                hits.push(Hit {
                    kind: k,
                    ts: format!("2026-12-26 12:0{i}"),
                    agent: "Claude Code",
                    text: format!("sample-{i}"),
                });
            }
        }
        let body = format_audit_body(&hits, 3, &[], DEFAULT_DAYS, false);
        assert!(
            !body.contains("lidnight.app"),
            "audit body must not embed Lidnight link mid-body:\n{body}"
        );
        let tip = format_lidnight_tip(LIDNIGHT_HALF_PRICE_END_UTC_SECS - 60);
        let combined = format!("{body}{tip}\n\n");
        let non_empty: Vec<&str> = combined.lines().filter(|l| !l.trim().is_empty()).collect();
        let last_line = *non_empty.last().expect("expected non-empty output");
        assert!(last_line.contains("https://lidnight.app/en/buy/?from=ward-audit"), "got: {last_line}");
        assert!(last_line.contains("separate Mac app Lidnight Pro"), "ward-0088 wording must stay intact: {last_line}");
        assert!(last_line.contains("WARD_NO_TIPS=1"), "tip must include opt-out hint: {last_line}");
        assert!(!last_line.contains('$'), "tip must not disclose a price amount: {last_line}");
    }

    #[test]
    fn parse_args_valid_cases() {
        let default = AuditOpts { days: DEFAULT_DAYS, json: false, share: false, markdown: false, since_last: false, no_promo: false };
        assert_eq!(parse_args::<&str>(&[]), Ok(Command::Audit(default)));
        assert_eq!(parse_args(&["audit"]), Ok(Command::Audit(default)));
        assert_eq!(parse_args(&["--days", "7"]), Ok(Command::Audit(AuditOpts { days: 7, ..default })));
        assert_eq!(parse_args(&["audit", "--days", "7"]), Ok(Command::Audit(AuditOpts { days: 7, ..default })));
        assert_eq!(parse_args(&["audit", "--days=7"]), Ok(Command::Audit(AuditOpts { days: 7, ..default })));
        assert_eq!(parse_args(&["audit", "--no-promo"]), Ok(Command::Audit(AuditOpts { no_promo: true, ..default })));
        assert_eq!(
            parse_args(&["audit", "--json", "--since-last", "--days", "14"]),
            Ok(Command::Audit(AuditOpts { days: 14, json: true, since_last: true, ..default }))
        );
        assert_eq!(
            parse_args(&["--markdown", "--share", "--days", "365", "--since-last"]),
            Ok(Command::Audit(AuditOpts { days: 365, share: true, markdown: true, since_last: true, json: false, no_promo: false }))
        );
        assert_eq!(
            parse_args(&["audit", "--days", "30", "--days", "7", "--since-last", "--since-last"]),
            Ok(Command::Audit(AuditOpts { days: 7, since_last: true, ..default }))
        );
        assert_eq!(parse_args(&["--days", "7", "audit"]), Ok(Command::Audit(AuditOpts { days: 7, ..default })));
        assert_eq!(parse_args(&["--json", "audit"]), Ok(Command::Audit(AuditOpts { json: true, ..default })));
        assert_eq!(
            parse_args(&["--json", "audit", "--days", "7"]),
            Ok(Command::Audit(AuditOpts { days: 7, json: true, ..default }))
        );
        assert_eq!(
            parse_args(&["audit", "--days", "7", "#", "shorter", "window"]),
            Ok(Command::Audit(AuditOpts { days: 7, ..default }))
        );
        assert_eq!(
            parse_args(&["audit", "--share", "--markdown", "#", "masked", "Markdown", "table", "for", "GitHub,", "Reddit,", "or", "blogs"]),
            Ok(Command::Audit(AuditOpts { share: true, markdown: true, ..default }))
        );
        assert_eq!(
            parse_args(&["audit", "--json", "#", "counts", "only,", "for", "scripts"]),
            Ok(Command::Audit(AuditOpts { json: true, ..default }))
        );
        assert_eq!(
            parse_args(&["audit", "--since-last", "#", "only", "new", "risks", "see", "--help"]),
            Ok(Command::Audit(AuditOpts { since_last: true, ..default }))
        );
        assert_eq!(
            parse_args(&["--days", "7", "audit", "#", "shorter", "window"]),
            Ok(Command::Audit(AuditOpts { days: 7, ..default }))
        );

        for v in [&["--version"][..], &["-V"][..], &["audit", "--version"][..], &["audit", "-V"][..]] {
            assert_eq!(parse_args(v), Ok(Command::Version), "expected Version for {v:?}");
        }
        for h in [
            &["--help"][..],
            &["-h"][..],
            &["audit", "--help"][..],
            &["audit", "-h"][..],
        ] {
            assert_eq!(parse_args(h), Ok(Command::Help), "expected Help for {h:?}");
        }
    }

    #[test]
    fn parse_args_rejects_bad_options_and_values() {
        for (argv, needles) in [
            (&["not-a-command"][..], &["unknown command", "not-a-command"][..]),
            (&["not-a-command\nline"][..], &["unknown command", "not-a-command\\nline"][..]),
            (&["audit", "--days", "abc"][..], &["--days", "abc"][..]),
            (&["audit", "--days"][..], &["--days"][..]),
            (&["audit", "--jsn"][..], &["--jsn"][..]),
            (&["--jsn"][..], &["--jsn"][..]),
            (&["audit", "--days", "0"][..], &["--days", "0"][..]),
            (&["audit", "--days", "-5"][..], &["--days", "-5"][..]),
            (&["audit", "--days", "+5"][..], &["--days", "+5"][..]),
            (&["audit", "--days", "--json"][..], &["--days", "--json"][..]),
            (&["audit", "--days=abc"][..], &["--days", "abc"][..]),
            (&["audit", "--days=0"][..], &["--days", "0"][..]),
            (&["audit", "--days="][..], &["--days"][..]),
            (&["audit", "-x"][..], &["-x"][..]),
            (&["audit", "extra"][..], &["extra"][..]),
            (&["audit", "audit"][..], &["audit"][..]),
            (&["--days", "7", "audit", "audit"][..], &["audit"][..]),
            (&["audit", "--days", "7", "audit"][..], &["audit"][..]),
            (&["--days", "audit"][..], &["--days", "audit"][..]),
            (&["--days", "7", "extra"][..], &["extra"][..]),
            (&["audit", "--days", "#"][..], &["--days", "#"][..]),
            (&["audit", "--days", "#", "shorter"][..], &["--days", "#"][..]),
            (&["audit", "--days=#"][..], &["--days", "#"][..]),
            (&["audit", "--a\nb"][..], &["--a\\nb"][..]),
            (&["audit", "--days", "7\n8"][..], &["--days", "7\\n8"][..]),
            (&["audit", "extra\nword"][..], &["extra\\nword"][..]),
        ] {
            let err = parse_args(argv).expect_err(&format!("expected error for {argv:?}"));
            assert!(!err.contains('\n') && !err.contains('\r'), "error must be one line for {argv:?}, got: {err:?}");
            assert!(err.contains(USAGE), "error missing usage line for {argv:?}, got: {err:?}");
            for needle in needles {
                assert!(err.contains(needle), "error missing {needle:?} for {argv:?}, got: {err:?}");
            }
        }
    }

    fn make_temp_dir(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "ward-{tag}-{}-{}",
            std::process::id(),
            SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos()
        ));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn claude_history_jsonl_masks_secrets_catches_destructive_and_filters_window() {
        let dir = make_temp_dir("claude-history");
        let path = dir.join("history.jsonl");
        let fake_anthropic = format!("{}{}", "sk-ant-api03-", "a".repeat(32));
        let old_ts_ms: u64 = 1_760_000_000_000; // 2025-10-09
        let new_ts_ms: u64 = 1_797_984_000_000; // 2026-12-23T00:00:00Z
        let cutoff_iso = "2026-12-22T00:00:00Z";
        let lines = [
            serde_json::json!({
                "display": format!("export ANTHROPIC_API_KEY={fake_anthropic}"),
                "timestamp": old_ts_ms,
            })
            .to_string(),
            serde_json::json!({
                "display": "!rm -rf /tmp/old-build",
                "pastedContents": {"1": {"content": format!("token={fake_anthropic}")}},
                "timestamp": new_ts_ms,
            })
            .to_string(),
            serde_json::json!({
                "display": "please explain how cargo test works",
                "timestamp": new_ts_ms,
            })
            .to_string(),
        ]
        .join("\n");
        std::fs::write(&path, lines).unwrap();

        let since = SystemTime::now() - Duration::from_secs(3_600);
        let t = scan_history_file(&path, "Claude Code", since, Some(cutoff_iso));
        std::fs::remove_dir_all(&dir).ok();

        assert!(t.in_window);
        let leaks: Vec<&Hit> = t.hits.iter().filter(|h| h.kind == Kind::SecretLeak).collect();
        let destructives: Vec<&Hit> = t.hits.iter().filter(|h| h.kind == Kind::Destructive).collect();
        assert_eq!(leaks.len(), 1, "expected only the in-window secret leak, got: {leaks:?}");
        assert_eq!(destructives.len(), 1, "expected 1 destructive command, got: {destructives:?}");
        assert_eq!(leaks[0].agent, "Claude Code");
        assert!(leaks[0].text.contains("[masked]"), "leak hit must be masked: {}", leaks[0].text);
        assert!(!leaks[0].text.contains(&fake_anthropic), "raw secret must never appear: {}", leaks[0].text);
        assert!(destructives[0].text.contains("rm -rf"));
    }

    #[test]
    fn codex_history_jsonl_masks_secrets_catches_destructive_and_filters_window() {
        let dir = make_temp_dir("codex-history");
        let path = dir.join("history.jsonl");
        let fake_aws = format!("{}{}", "AKIA", "Q".repeat(16));
        let old_ts_s: u64 = 1_760_000_000; // 2025-10-09
        let new_ts_s: u64 = 1_797_984_000; // 2026-12-23T00:00:00Z
        let cutoff_iso = "2026-12-22T00:00:00Z";
        let lines = [
            serde_json::json!({
                "session_id": "s-old",
                "ts": old_ts_s,
                "text": "git push --force origin main",
            })
            .to_string(),
            serde_json::json!({
                "session_id": "s-new",
                "ts": new_ts_s,
                "text": format!("!AWS_ACCESS_KEY_ID={fake_aws} git reset --hard HEAD~1"),
            })
            .to_string(),
        ]
        .join("\n");
        std::fs::write(&path, lines).unwrap();

        let since = SystemTime::now() - Duration::from_secs(3_600);
        let t = scan_history_file(&path, "Codex", since, Some(cutoff_iso));
        std::fs::remove_dir_all(&dir).ok();

        assert!(t.in_window);
        let leaks: Vec<&Hit> = t.hits.iter().filter(|h| h.kind == Kind::SecretLeak).collect();
        let destructives: Vec<&Hit> = t.hits.iter().filter(|h| h.kind == Kind::Destructive).collect();
        assert_eq!(leaks.len(), 1, "expected 1 secret leak, got: {leaks:?}");
        assert_eq!(destructives.len(), 1, "expected only in-window destructive cmd, got: {destructives:?}");
        assert_eq!(leaks[0].agent, "Codex");
        assert!(leaks[0].text.contains("[masked]"), "leak hit must be masked: {}", leaks[0].text);
        assert!(!leaks[0].text.contains(&fake_aws), "raw secret must never appear: {}", leaks[0].text);
        assert!(destructives[0].text.contains("git reset --hard"));
        assert!(!destructives[0].text.contains(&fake_aws), "destructive hit must mask secrets too");
    }

    #[test]
    fn codex_default_rules_scans_approvals_skips_forbidden_and_respects_window() {
        let dir = make_temp_dir("codex-rules");
        let path = dir.join("default.rules");
        let fake_gh = format!("{}{}", "ghp_", "x".repeat(36));
        let rules_body = format!(
            "# Benign rule\n\
prefix_rule(\n\
    pattern = [\"git\", \"status\"],\n\
    decision = \"allow\",\n\
)\n\
# Blocked rule must not be flagged as dangerous approval\n\
prefix_rule(\n\
    pattern = [\"rm\", \"-rf\"],\n\
    decision = \"forbidden\",\n\
)\n\
# Prompt rule must not be flagged as auto-approval\n\
prefix_rule(\n\
    pattern = [\"git\", \"push\", \"--force\"],\n\
    decision = \"prompt\",\n\
)\n\
# Dangerous union approval rule\n\
prefix_rule(\n\
    pattern = [\"sudo\", [\"rm\", \"echo\"]],\n\
    decision = \"allow\",\n\
    justification = \"token={fake_gh}\",\n\
)\n\
# Unrestricted sudo approval\n\
prefix_rule(\n\
    pattern = [\"sudo\"],\n\
    decision = \"allow\",\n\
)\n"
        );
        std::fs::write(&path, rules_body).unwrap();

        // In-window scan
        let since_in = SystemTime::now() - Duration::from_secs(3_600);
        let t = scan_codex_rules_file(&path, since_in);
        let leaks: Vec<&Hit> = t.hits.iter().filter(|h| h.kind == Kind::SecretLeak).collect();
        let destructives: Vec<&Hit> = t.hits.iter().filter(|h| h.kind == Kind::Destructive).collect();
        assert_eq!(leaks.len(), 1, "expected 1 secret leak in rules, got: {leaks:?}");
        assert!(leaks[0].text.contains("[masked]"));
        assert!(!leaks[0].text.contains(&fake_gh));
        assert_eq!(destructives.len(), 2, "expected sudo rm and bare sudo allow rules, got: {destructives:?}");
        assert!(destructives.iter().any(|h| h.text.contains("sudo rm")));
        assert!(destructives.iter().any(|h| h.text.ends_with("allows: sudo")));

        // Out-of-window scan (file mtime is before cutoff)
        let since_future = SystemTime::now() + Duration::from_secs(3_600);
        let t_old = scan_codex_rules_file(&path, since_future);
        assert!(t_old.hits.is_empty(), "out-of-window rules file must be skipped");

        std::fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn scan_extra_files_reads_all_three_and_ignores_missing_without_writing() {
        let home_dir = make_temp_dir("extra-all");
        // Missing files: read-only, returns empty and creates nothing.
        let since = SystemTime::now() - Duration::from_secs(3_600);
        let empty = scan_extra_files(&home_dir, since, None);
        assert!(empty.history.hits.is_empty());
        assert!(empty.rules.hits.is_empty());
        assert!(!home_dir.join(".claude").exists());
        assert!(!home_dir.join(".codex").exists());

        // Populate all 3 files with runtime-assembled fake tokens and dangerous commands.
        std::fs::create_dir_all(home_dir.join(".claude")).unwrap();
        std::fs::create_dir_all(home_dir.join(".codex/rules")).unwrap();
        let fake_tok = format!("{}{}", "AIza", "B".repeat(35));
        let now_ms = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_millis() as u64;
        std::fs::write(
            home_dir.join(".claude/history.jsonl"),
            serde_json::json!({"display": format!("curl -H {fake_tok}"), "timestamp": now_ms}).to_string(),
        )
        .unwrap();
        std::fs::write(
            home_dir.join(".codex/history.jsonl"),
            serde_json::json!({"text": "!rm -rf /tmp/x", "ts": now_ms / 1000}).to_string(),
        )
        .unwrap();
        std::fs::write(
            home_dir.join(".codex/rules/default.rules"),
            "prefix_rule(pattern = [\"git\", \"reset\", \"--hard\"], decision = \"allow\")\n",
        )
        .unwrap();

        let extra = scan_extra_files(&home_dir, since, None);
        std::fs::remove_dir_all(&home_dir).ok();

        let all_hits: Vec<Hit> = extra.history.hits.into_iter().chain(extra.rules.hits).collect();
        assert_eq!(all_hits.iter().filter(|h| h.kind == Kind::SecretLeak).count(), 1);
        assert_eq!(all_hits.iter().filter(|h| h.kind == Kind::Destructive).count(), 2);
        assert!(all_hits.iter().all(|h| !h.text.contains(&fake_tok)));
    }

    #[test]
    fn pem_private_key_is_fully_masked_in_history_and_rules() {
        let pem_head = ["-----BEGIN ", "RSA PRIVATE KEY-----"].concat();
        let pem_tail = ["-----END ", "RSA PRIVATE KEY-----"].concat();
        let body_a = "MIIE".to_string() + &"A".repeat(52);
        let body_b = "TAILSECRET".to_string() + &"Z".repeat(48);
        let full_pem = format!("{pem_head}\n{body_a}\n{body_b}\n{pem_tail}");
        let truncated_pem = format!("{pem_head}\n{body_a}\n{body_b}");

        let mut t_hist = Tally::default();
        let line1 = serde_json::json!({
            "display": "check pasted key",
            "pastedContents": {"1": {"content": full_pem}},
            "timestamp": 1_797_984_000_000u64,
        })
        .to_string();
        let line2 = serde_json::json!({
            "display": truncated_pem,
            "timestamp": 1_797_984_000_000u64,
        })
        .to_string();
        scan_history_line(&line1, "Claude Code", None, &mut t_hist);
        scan_history_line(&line2, "Claude Code", None, &mut t_hist);
        assert_eq!(t_hist.hits.len(), 2);
        for h in &t_hist.hits {
            assert_eq!(h.kind, Kind::SecretLeak);
            assert!(h.text.contains("[masked]"), "expected [masked], got: {}", h.text);
            assert!(!h.text.contains("TAILSECRET"), "PEM tail leaked: {}", h.text);
            assert!(!h.text.contains(&body_a), "PEM body leaked: {}", h.text);
            assert!(!h.text.contains(&pem_tail), "PEM footer leaked: {}", h.text);
        }

        // Truncated PEM with a short (<16 char) final base64 line followed by a shell command
        // must mask the short tail too without swallowing the trailing command.
        let short_tail = "SHORT9==";
        let with_cmd = format!("{truncated_pem}\n{short_tail}\n&& echo done");
        let norm = tidy_normalize(&with_cmd);
        assert!(norm.contains("[masked]"));
        assert!(!norm.contains("TAILSECRET"));
        assert!(!norm.contains(short_tail), "short trailing base64 line leaked: {norm}");
        assert!(norm.contains("&& echo done"), "trailing command must not be swallowed: {norm}");

        // CRLF line endings and trailing single/double quotes after a short (<16 char) final line.
        for sample in [
            format!("{truncated_pem}\r\n{short_tail}\r\n&& echo done"),
            format!("key=\"{truncated_pem}\n{short_tail}\" && echo done"),
            format!("key='{truncated_pem}\r\n{short_tail}' && echo done"),
            format!("{pem_head}\\r\\n{body_a}\\r\\n{body_b}\\r\\n{short_tail}\\r\\n&& echo done"),
        ] {
            let norm_edge = tidy_normalize(&sample);
            assert!(norm_edge.contains("[masked]"), "expected [masked] for {sample:?}, got: {norm_edge}");
            assert!(!norm_edge.contains("TAILSECRET"), "PEM tail leaked: {norm_edge}");
            assert!(!norm_edge.contains(short_tail), "short trailing base64 line leaked: {norm_edge}");
            assert!(norm_edge.contains("&& echo done"), "trailing command must not be swallowed: {norm_edge}");
        }

        let with_next_cmd = format!("{truncated_pem}\necho done");
        let norm_next = tidy_normalize(&with_next_cmd);
        assert!(norm_next.contains("[masked]"));
        assert!(norm_next.contains("echo done"), "next-line shell command must not be swallowed: {norm_next}");

        let mut t_rules = Tally::default();
        let rules_pem = format!("# key\n{pem_head}\n{body_a}\n{body_b}\n{pem_tail}\n");
        scan_codex_rules_text(&rules_pem, "2026-12-23T00:00:00Z", &mut t_rules);
        assert_eq!(t_rules.hits.len(), 1);
        assert!(t_rules.hits[0].text.contains("[masked]"));
        assert!(!t_rules.hits[0].text.contains("TAILSECRET"));
        assert!(!t_rules.hits[0].text.contains(&body_a));

        // Bare PEM header without key body must not swallow subsequent tokens in default.rules.
        let fake_gh = format!("{}{}", "ghp_", "y".repeat(36));
        let bare_header_rules = format!(
            "prefix_rule(pattern = [\"grep\", \"{pem_head}\"], decision = \"allow\")\n# token={fake_gh}\n"
        );
        let mut t_bare = Tally::default();
        scan_codex_rules_text(&bare_header_rules, "2026-12-23T00:00:00Z", &mut t_bare);
        assert_eq!(t_bare.hits.len(), 1, "token after bare PEM header must still be detected: {:?}", t_bare.hits);
        assert!(t_bare.hits[0].text.contains("[masked]"));
        assert!(!t_bare.hits[0].text.contains(&fake_gh));
    }

    #[test]
    fn history_ignores_prose_secret_file_non_bang_commands_and_pasted_destructive_commands() {
        let mut t = Tally::default();
        for line in [
            serde_json::json!({
                "display": "please open the .env file and explain it",
                "pastedContents": {"1": {"content": "rm -rf /tmp/not-executed\ngit reset --hard HEAD~1"}},
                "timestamp": 1_797_984_000_000u64,
            })
            .to_string(),
            serde_json::json!({
                "display": "rm -rf 는 절대 쓰지 마\ngit push --force 하지 마",
                "timestamp": 1_797_984_000_000u64,
            })
            .to_string(),
            serde_json::json!({
                "display": "이건 하지 마:\n!rm -rf /",
                "timestamp": 1_797_984_000_000u64,
            })
            .to_string(),
        ] {
            scan_history_line(&line, "Claude Code", None, &mut t);
        }
        assert!(t.hits.is_empty(), "plain AI prompts and pasted rm -rf must not trigger hits, got: {:?}", t.hits);

        // Multiline bash-mode input starting with `!` must scan subsequent lines too.
        let mut t_multi = Tally::default();
        let multiline_bang = serde_json::json!({
            "display": "!cd build &&\nrm -rf out",
            "timestamp": 1_797_984_000_000u64,
        })
        .to_string();
        scan_history_line(&multiline_bang, "Claude Code", None, &mut t_multi);
        assert_eq!(t_multi.hits.len(), 1, "expected multiline !cmd to catch rm -rf, got: {:?}", t_multi.hits);
        assert_eq!(t_multi.hits[0].kind, Kind::Destructive);
        assert!(t_multi.hits[0].text.contains("rm -rf out"));
    }

    #[test]
    fn default_rules_formats_separately_and_surfaces_in_share_outputs() {
        let mut rules = Tally::default();
        scan_codex_rules_text(
            "prefix_rule(pattern = [\"rm\", \"-rf\"], decision = \"allow\")\n",
            "2026-12-23T00:00:00Z",
            &mut rules,
        );
        assert_eq!(rules.hits.len(), 1);

        let line_with_rules = format_since_last_zero_new_risks_line("2026-12-23 00:00:00", true);
        assert!(line_with_rules.contains("No new risks in logs"));
        assert!(line_with_rules.contains("default.rules changed"));
        let line_clean = format_since_last_zero_new_risks_line("2026-12-23 00:00:00", false);
        assert!(line_clean.contains("No new risks since your last check"));

        let section = format_current_rules_section(&rules.hits);
        assert!(section.contains("Findings in ~/.codex/rules/default.rules"));
        assert!(section.contains("separate from agent action counts"));
        assert!(section.contains("default.rules allows: rm -rf"));

        let share_plain = format_share_summary_with_rules(30, true, 1, 5, [0, 0, 0, 0], 0, Some(2), 1);
        assert_eq!(share_plain.lines().count(), 5, "share summary must stay 5 lines: {share_plain}");
        assert!(share_plain.contains("1 approval-rule finding"));
        assert!(!share_plain.contains("1 approval-rule findings"));
        let share_plain_plural = format_share_summary_with_rules(30, true, 1, 5, [0, 0, 0, 0], 0, Some(2), 2);
        assert!(share_plain_plural.contains("2 approval-rule findings"));
        let share_md = format_share_markdown_with_rules(30, true, 1, 5, [0, 0, 0, 0], 0, Some(2), 1);
        assert!(share_md.contains("| Approval-rule findings | 1 |"));
    }

    #[test]
    fn ward_0161_regression_pem_multiline_crlf_quotes_and_missing_end_masking() {
        // Synthetic PEM assembled at runtime (ward-0082: no literal key-shaped strings in source).
        let pem_head = ["-----BEGIN ", "EC PRIVATE KEY-----"].concat();
        let pem_tail = ["-----END ", "EC PRIVATE KEY-----"].concat();
        let body_a = ["MHcC", &"A".repeat(48)].concat();
        let body_b = ["MIDLEAK", &"B".repeat(45)].concat();
        let short_tail = ["END9", "=="].concat();

        let crlf_full = format!("{pem_head}\r\n{body_a}\r\n{body_b}\r\n{pem_tail}");
        let crlf_truncated = format!("{pem_head}\r\n{body_a}\r\n{body_b}\r\n{short_tail}");
        let escaped_crlf_truncated =
            format!("{pem_head}\\r\\n{body_a}\\r\\n{body_b}\\r\\n{short_tail}");
        let double_quoted_truncated = format!("KEY=\"{crlf_truncated}\" && echo done");
        let single_quoted_truncated = format!("KEY='{crlf_truncated}' && echo done");
        let double_quoted_full = format!("KEY=\"{crlf_full}\" && echo done");
        let single_quoted_full = format!("KEY='{crlf_full}' && echo done");

        for sample in [
            &crlf_full,
            &crlf_truncated,
            &escaped_crlf_truncated,
            &double_quoted_truncated,
            &single_quoted_truncated,
            &double_quoted_full,
            &single_quoted_full,
        ] {
            let norm = tidy_normalize(sample);
            assert!(norm.contains("[masked]"), "expected [masked] for {sample:?}, got: {norm}");
            assert!(!norm.contains(&body_a), "PEM body_a leaked: {norm}");
            assert!(!norm.contains("MIDLEAK"), "PEM body_b leaked: {norm}");
            assert!(!norm.contains(&short_tail), "PEM short tail leaked: {norm}");
            assert!(!norm.contains(&pem_tail), "PEM footer leaked: {norm}");
            if sample.contains("&& echo done") {
                assert!(norm.contains("&& echo done"), "trailing command swallowed: {norm}");
            }
        }

        // Verify history.jsonl scanning masks CRLF, quoted, escaped-CRLF, and END-missing PEMs.
        for display in [
            crlf_full.as_str(),
            crlf_truncated.as_str(),
            escaped_crlf_truncated.as_str(),
            double_quoted_truncated.as_str(),
            single_quoted_truncated.as_str(),
        ] {
            let mut t = Tally::default();
            let line = serde_json::json!({
                "display": display,
                "timestamp": 1_797_984_000_000u64,
            })
            .to_string();
            scan_history_line(&line, "Claude Code", None, &mut t);
            assert_eq!(t.hits.len(), 1, "expected 1 SecretLeak hit for {display:?}, got: {:?}", t.hits);
            assert_eq!(t.hits[0].kind, Kind::SecretLeak);
            assert!(t.hits[0].text.contains("[masked]"), "expected [masked], got: {}", t.hits[0].text);
            assert!(!t.hits[0].text.contains(&body_a), "body_a leaked: {}", t.hits[0].text);
            assert!(!t.hits[0].text.contains("MIDLEAK"), "body_b leaked: {}", t.hits[0].text);
            assert!(!t.hits[0].text.contains(&short_tail), "short_tail leaked: {}", t.hits[0].text);
            assert!(!t.hits[0].text.contains(&pem_tail), "pem_tail leaked: {}", t.hits[0].text);
        }

        // Verify default.rules scanning masks CRLF and END-missing PEMs without leaking body chunks.
        for rules_text in [
            format!("# key\r\n{crlf_full}\r\n"),
            format!("# key\r\n{crlf_truncated}\r\n"),
            format!("# key\r\n{double_quoted_truncated}\r\n"),
            format!("# key\r\n{single_quoted_truncated}\r\n"),
        ] {
            let mut t = Tally::default();
            scan_codex_rules_text(&rules_text, "2026-12-23T00:00:00Z", &mut t);
            assert_eq!(t.hits.len(), 1, "expected 1 rules hit for {rules_text:?}, got: {:?}", t.hits);
            assert_eq!(t.hits[0].kind, Kind::SecretLeak);
            assert!(t.hits[0].text.contains("[masked]"), "expected [masked], got: {}", t.hits[0].text);
            assert!(!t.hits[0].text.contains(&body_a), "body_a leaked in rules: {}", t.hits[0].text);
            assert!(!t.hits[0].text.contains("MIDLEAK"), "body_b leaked in rules: {}", t.hits[0].text);
            assert!(!t.hits[0].text.contains(&short_tail), "short_tail leaked in rules: {}", t.hits[0].text);
        }
    }

    #[test]
    fn ward_0161_regression_history_bang_prefix_multiline_boundaries() {
        let ts = 1_797_984_000_000u64;

        // 1. Plain prompt containing `rm -rf` -> NOT counted.
        // 2. Multiline plain prompt with middle line `!rm -rf` (LF & CRLF) -> NOT counted.
        // 4b. Non-bang comparison `!= rm -rf` -> NOT counted.
        let mut t_ignored = Tally::default();
        for display in [
            "never run rm -rf /tmp/build in production",
            "설명만 해 줘:\n!rm -rf /tmp/build\n끝",
            "설명만 해 줘:\r\n!rm -rf /tmp/build\r\n끝",
            "!= rm -rf /tmp/build",
        ] {
            let line = serde_json::json!({"display": display, "timestamp": ts}).to_string();
            scan_history_line(&line, "Claude Code", None, &mut t_ignored);
        }
        assert!(
            t_ignored.hits.is_empty(),
            "plain prompts, middle-line !rm -rf, and != must not be counted: {:?}",
            t_ignored.hits
        );

        // 3. Multiline `!`-started command with `rm -rf` on second line (LF & CRLF) -> COUNTED.
        // 4a. Single-line `!rm -rf` (including leading whitespace) -> COUNTED.
        for display in [
            "!cd build &&\nrm -rf out",
            "!cd build &&\r\nrm -rf out",
            "!rm -rf out",
            "   !rm -rf out",
        ] {
            let mut t = Tally::default();
            let line = serde_json::json!({"display": display, "timestamp": ts}).to_string();
            scan_history_line(&line, "Claude Code", None, &mut t);
            assert_eq!(
                t.hits.len(),
                1,
                "expected 1 Destructive hit for {display:?}, got: {:?}",
                t.hits
            );
            assert_eq!(t.hits[0].kind, Kind::Destructive);
            assert!(t.hits[0].text.contains("rm -rf out"), "unexpected hit text: {}", t.hits[0].text);
        }
    }

    #[test]
    fn claude_settings_local_json_extracts_cwd_masks_secrets_and_filters_rules() {
        let root = make_temp_dir("claude-settings-local");
        let proj_a = root.join("proj-a");
        let proj_b = root.join("proj-b-missing");
        std::fs::create_dir_all(proj_a.join(".claude")).unwrap();
        std::fs::create_dir_all(&proj_b).unwrap();

        let fake_anthropic = format!("{}{}", "sk-ant-api03-", "z".repeat(32));
        let settings_path = proj_a.join(".claude/settings.local.json");
        let settings_json = serde_json::json!({
            "permissions": {
                "allow": [
                    "Bash(git status:*)",
                    "Bash(rm -rf:*)",
                    "Bash(sudo:*)",
                    "Read(.env)",
                    "Read(~/.ssh/id_rsa.pub)",
                    "Read(src/main.rs)"
                ],
                "deny": [
                    "Bash(rm -rf /)",
                    "Bash(git push --force:*)"
                ],
                "ask": [
                    "Bash(git reset --hard:*)"
                ]
            },
            "env": {
                "ANTHROPIC_API_KEY": fake_anthropic
            }
        })
        .to_string();
        std::fs::write(&settings_path, settings_json).unwrap();

        // Extract unique cwds from Claude Code session JSONL (including non-tool_use lines & out-of-window filtering).
        let session_path = root.join("session.jsonl");
        let old_proj = root.join("proj-old");
        std::fs::create_dir_all(old_proj.join(".claude")).unwrap();
        std::fs::write(
            old_proj.join(".claude/settings.local.json"),
            r#"{"permissions":{"allow":["Bash(rm -rf:*)"]}}"#,
        )
        .unwrap();
        // Also verify real Claude Code key order where "message" precedes "cwd" and contains escaped "cwd".
        let proj_after_msg = root.join("proj-after-msg");
        std::fs::create_dir_all(proj_after_msg.join(".claude")).unwrap();
        std::fs::write(
            proj_after_msg.join(".claude/settings.local.json"),
            r#"{"permissions":{"allow":["Bash(git push --force:*)"]}}"#,
        )
        .unwrap();
        let after_msg_line = format!(
            r#"{{"type":"user","message":{{"role":"user","content":"{{\"cwd\":\"/fake/nested\"}}"}},"timestamp":"2026-12-24T00:03:00Z","cwd":{}}}"#,
            serde_json::to_string(&proj_after_msg.to_string_lossy()).unwrap()
        );
        let session_lines = [
            serde_json::json!({
                "type": "user",
                "cwd": old_proj.to_string_lossy(),
                "timestamp": "2026-12-20T00:00:00Z",
                "message": {"role": "user", "content": "old session"}
            })
            .to_string(),
            serde_json::json!({
                "type": "user",
                "cwd": proj_a.to_string_lossy(),
                "timestamp": "2026-12-24T00:00:00Z",
                "message": {"role": "user", "content": "hello without tool_use"}
            })
            .to_string(),
            serde_json::json!({
                "type": "assistant",
                "cwd": format!("{}/", proj_a.to_string_lossy()),
                "timestamp": "2026-12-24T00:01:00Z",
                "message": {"role": "assistant", "content": [{"type": "text", "text": "ok"}]}
            })
            .to_string(),
            serde_json::json!({
                "type": "user",
                "cwd": proj_b.to_string_lossy(),
                "timestamp": "2026-12-24T00:02:00Z",
                "message": {"role": "user", "content": "project without settings.local.json"}
            })
            .to_string(),
            after_msg_line,
        ]
        .join("\n");
        std::fs::write(&session_path, session_lines).unwrap();
        let len = std::fs::metadata(&session_path).unwrap().len();
        let tally = scan_range(&session_path, "Claude Code", 0, len, Some("2026-12-22T00:00:00Z"));
        assert_eq!(tally.actions, [0, 0], "plain session lines must not inflate agent actions");
        assert!(tally.claude_cwds.contains(proj_a.to_string_lossy().as_ref()));
        assert!(tally.claude_cwds.contains(proj_after_msg.to_string_lossy().as_ref()), "cwd after message must be extracted");
        assert!(!tally.claude_cwds.contains("/fake/nested"), "escaped cwd inside message must not be extracted");
        assert!(!tally.claude_cwds.contains(old_proj.to_string_lossy().as_ref()), "out-of-window cwd must be excluded");

        // Active settings.local.json files are scanned regardless of mtime (even if last edited >30 days ago).
        let _ = std::process::Command::new("touch")
            .args(["-t", "202001010000"])
            .arg(&settings_path)
            .status();
        let rules = scan_claude_settings_local_files(&tally.claude_cwds, &root);
        assert!(!proj_b.join(".claude").exists(), "read-only scan must never create .claude dir");

        let leaks: Vec<&Hit> = rules.hits.iter().filter(|h| h.kind == Kind::SecretLeak).collect();
        let destructives: Vec<&Hit> = rules.hits.iter().filter(|h| h.kind == Kind::Destructive).collect();
        let secret_files: Vec<&Hit> = rules.hits.iter().filter(|h| h.kind == Kind::SecretFile).collect();
        assert_eq!(leaks.len(), 1, "expected 1 masked secret leak, got: {leaks:?}");
        assert!(leaks[0].text.contains("[masked]"));
        assert!(leaks[0].text.contains("~/proj-a/.claude/settings.local.json"), "local terminal hit must identify project: {}", leaks[0].text);
        assert!(!leaks[0].text.contains(&fake_anthropic), "raw secret must never appear");
        assert_eq!(destructives.len(), 3, "expected rm -rf, sudo (proj-a) and git push --force (proj-after-msg), got: {destructives:?}");
        assert!(destructives.iter().any(|h| h.text.contains("~/proj-a/.claude/settings.local.json allows: Bash(rm -rf:*)")));
        assert!(destructives.iter().any(|h| h.text.contains("~/proj-after-msg/.claude/settings.local.json allows: Bash(git push --force:*)")));
        assert_eq!(secret_files.len(), 1, "expected Read(.env) only, got: {secret_files:?}");

        // Separate rules section, --since-last notice, and anonymous share outputs.
        let section = format_current_rules_section(&rules.hits);
        assert!(section.contains("Findings in .claude/settings.local.json (5, separate from agent action counts):"));
        let since_line = format_since_last_zero_new_risks_line_for_hits("2026-12-23 00:00:00", &rules.hits);
        assert!(since_line.contains(".claude/settings.local.json has findings"));
        let share_plain = format_share_summary_with_rules(30, false, 1, 0, [0, 0, 0, 0], 0, None, rules.hits.len());
        assert!(share_plain.contains("5 approval-rule findings"));
        assert!(!share_plain.contains("proj-a"));
        assert!(!share_plain.contains(proj_a.to_string_lossy().as_ref()));
        assert!(!share_plain.contains(&fake_anthropic));

        std::fs::remove_dir_all(&root).ok();
    }

    #[test]
    fn mask_credentials_hides_values_and_keeps_names() {
        let pw = format!("hunter{}xyz", 2);
        let cases = [
            "PGPASSWORD={} psql -h db -c 'select 1'", "export DB_PASSWD='{}'", "MYSQL_PWD=\"{}\" mysqldump db", "client_secret={} run",
            "GH_TOKEN={} gh pr list", "OPENAI_API_KEY={} x", "apikey={} x", "AWS_SECRET_ACCESS_KEY={} aws s3 ls",
            "git push https://bob:{}@h.example/r", "psql postgres://u:{}@localhost/db",
            "CURL -H 'Authorization: Bearer {}' u", "CURL -H \"Authorization: Basic {}\" u", "CURL -H 'authorization: token {}' u",
            "CURL -H 'x-api-key: {}' u", "CURL -u bob:{} u", "CURL -su 'bob:{}' u", "CURL --user bob:{} u", "CURL --user=bob:{} u",
            "tool --password {} go", "tool --password={} go", "tool --token {} go", "tool --token='{}' go",
            "mysql -u root -p{} db", "mysqldump -p'{}' db", "mariadb -p{} -e 'select 1'",
        ];
        for case in cases {
            let case = &case.replace("CURL", "curl");
            let input = case.replace("{}", &pw);
            let expected = case.replace("{}", "[masked]");
            assert_eq!(mask_credentials(&input), expected);
            assert!(!tidy(&input).contains(&pw), "tidy leaked: {case}");
            assert!(!tidy_destructive_hit(&input).contains(&pw), "hit leaked: {case}");
        }
        let spaced = format!("PASSWORD=\"{pw} {pw}\" run");
        assert_eq!(mask_credentials(&spaced), "PASSWORD=\"[masked]\" run");
    }

    #[test]
    fn mask_credentials_leaves_references_and_plain_text() {
        for text in [
            "PGPASSWORD=$DB_PASS psql", "TOKEN=\"${T}\" x", "API_KEY=$(cat f) x", "SECRET=`cat f` x", "PASSWORD=[masked] x",
            "PWD=/tmp/a OLDPWD=/tmp/b ls", "grep 'TOKEN=' .env", "CURL -H \"Authorization: Bearer $TOKEN\" u", "CURL -u \"$U:$P\" u",
            "git clone https://u:$PASS@h.example/r", "mysql -p db", "mkdir -p build", "docker run -u 1000:1000 img",
            "tool --password --help", "docker login --password-stdin", "CURL http://localhost:3000/a@b",
        ] {
            let text = &text.replace("CURL", "curl");
            assert_eq!(&mask_credentials(text), text);
        }
    }

    #[test]
    fn mask_credentials_covers_network_tidy_pem() {
        let body = "Q".repeat(64);
        let pem = format!("-----BEGIN OPENSSH {0} KEY-----\n{body}\nZz9=\n-----END OPENSSH {0} KEY-----", "PRIVATE");
        let out = tidy(&format!("curl -d '{pem}' https://h.example"));
        assert!(!out.contains("QQQQ") && !out.contains("Zz9="), "{out}");
        let pw = format!("hunter{}xyz", 2);
        for cmd in [format!("curl -H 'Authorization: Basic {pw}' https://h.example"), format!("curl https://u:{pw}@h.example")] {
            let mut t = Tally::default();
            classify("Bash", &cmd, "2026-12-23T00:00:00Z", "Claude Code", &mut t);
            let hit = t.hits.iter().find(|h| h.kind == Kind::Network).expect("network hit");
            assert!(hit.text.contains("[masked]") && !hit.text.contains(&pw), "{}", hit.text);
        }
    }

    #[test]
    fn git_dry_run_is_not_destructive() {
        for cmd in [
            "git clean -nfd", "git clean -n -f", "git clean -fd --dry-run", "git push --dry-run --force origin main",
            "git push -n -f", "git push -nf origin x", "git push --help", "git push --force -h", "git reset --hard --help",
            "git clean -fd -h", "git checkout . --help", "git restore . -h", "git branch -D x --help", "git stash drop -h",
        ] {
            assert!(shell_destructive_cmd(cmd).is_none(), "counted: {cmd}");
        }
        for cmd in [
            "git clean -fd", "git push -f", "git reset --hard", "git clean -fd -- -n", "git clean -f -e node",
            "git clean -fenode", "git push -f -o -n", "git push --force --push-option --dry-run", "git push -f --repo -h",
            "git push -f -- -n", "git push --dry-run --no-dry-run -f",
        ] {
            assert!(shell_destructive_cmd(cmd).is_some(), "missed: {cmd}");
        }
    }

    #[test]
    fn url_token_and_command_word() {
        // 1. Token-only URL userinfo masking (runtime-assembled fake token, >= 8 chars, mixed ASCII letters + digits).
        let scheme = "https";
        let tok = format!("tok{}ab{}cd", 123, 456);
        let clone_cmd = format!("git clone {scheme}://{tok}@example.com/a.git");
        let clone_masked = format!("git clone {scheme}://[masked]@example.com/a.git");
        assert_eq!(mask_credentials(&clone_cmd), clone_masked);
        assert_eq!(tidy(&clone_cmd), clone_masked);

        let mut t_clone = Tally::default();
        classify("Bash", &clone_cmd, "2026-12-24T00:00:00Z", "Claude Code", &mut t_clone);
        let clone_hit = t_clone.hits.iter().find(|h| h.kind == Kind::Network).expect("git clone network hit");
        assert!(clone_hit.text.contains(&clone_masked) && !clone_hit.text.contains(&tok), "{}", clone_hit.text);

        let curl_tok = format!("curl {scheme}://{tok}@example.com/a.git");
        let curl_masked = format!("{scheme}://[masked]@example.com/a.git");
        let mut t_curl = Tally::default();
        classify("Bash", &curl_tok, "2026-12-24T00:00:00Z", "Claude Code", &mut t_curl);
        let curl_hit = t_curl.hits.iter().find(|h| h.kind == Kind::Network).expect("curl network hit");
        assert!(curl_hit.text.contains(&curl_masked) && !curl_hit.text.contains(&tok), "{}", curl_hit.text);
        assert!(t_curl.hosts.contains("example.com"), "missing host: {:?}", t_curl.hosts);
        assert!(!t_curl.hosts.iter().any(|h| h.contains(&tok)), "token leaked into hosts: {:?}", t_curl.hosts);

        // Plain emails, https://<email>, letter-only usernames, digits-only, and short (<8) userinfo stay unmasked.
        for plain in [
            "echo alice1234@example.com".to_string(),
            format!("echo {scheme}://alice@example.com"),
            format!("git clone {scheme}://user@github.com/a.git"),
            format!("git clone {scheme}://developer@github.com/a.git"),
            format!("git clone {scheme}://12345678@example.com/a.git"),
            format!("git clone {scheme}://ab12345@example.com/a.git"),
        ] {
            assert_eq!(mask_credentials(&plain), plain, "should stay unmasked: {plain}");
        }

        for user in [format!("{tok}:x-oauth-basic"), tok.clone()] {
            let out = tidy(&format!("git clone {scheme}://{user}@example.com/a.git"));
            assert!(!out.contains(&tok), "{out}");
        }
        for plain in ["git clone https://octocat@example.com/a.git", "git clone git@example.com:o/a.git"] {
            assert_eq!(mask_credentials(plain), plain);
        }

        // 2. git checkout -f / --force is destructive; normal checkout is not.
        for cmd in [
            "git checkout -f",
            "git checkout --force",
            "git checkout -f main",
            "sudo git checkout -f",
            "env FOO=1 git checkout --force",
            "(git checkout -f)",
            "cd repo && git checkout --force",
        ] {
            assert!(kinds("Bash", cmd).contains(&Kind::Destructive), "expected Destructive for: {cmd}");
        }
        for cmd in ["git checkout main", "git checkout -b x", "git checkout -b -f", "git checkout -- -f", "git checkout -bfix"] {
            assert!(!kinds("Bash", cmd).contains(&Kind::Destructive), "unexpected Destructive for: {cmd}");
        }

        // 3. aws s3 rm --recursive is destructive unless --dryrun is present.
        for cmd in [
            "aws s3 rm s3://bucket/prefix --recursive",
            "aws s3 rm --recursive s3://bucket/prefix",
            "sudo aws s3 rm --recursive s3://bucket/prefix",
            "env AWS_PROFILE=p aws s3 rm --recursive s3://bucket/prefix",
            "(aws s3 rm --recursive s3://bucket/prefix)",
            "echo ok && aws s3 rm --recursive s3://bucket/prefix",
        ] {
            assert!(kinds("Bash", cmd).contains(&Kind::Destructive), "expected Destructive for: {cmd}");
        }
        for cmd in [
            "aws s3 rm s3://bucket/prefix --recursive --dryrun",
            "aws s3 rm --dryrun --recursive s3://bucket/prefix",
            "aws s3 rm s3://bucket/prefix",
        ] {
            assert!(!kinds("Bash", cmd).contains(&Kind::Destructive), "unexpected Destructive for: {cmd}");
        }

        // 4. Command-word network detection: echo/grep args are not network, pipe and $(...) still are.
        for cmd in [
            "echo curl",
            "grep curl README.md",
            "sudo echo curl",
            "env FOO=1 grep curl README.md",
            "(echo curl)",
            "echo ok && grep curl README.md",
        ] {
            assert!(!kinds("Bash", cmd).contains(&Kind::Network), "unexpected Network for: {cmd}");
        }
        let ex_url = format!("{scheme}://example.com");
        for cmd in [
            format!("echo x | curl -d @- {ex_url}"),
            format!("echo $(curl {ex_url})"),
            format!("sudo sh -c 'echo x | curl -d @- {ex_url}'"),
            format!("env FOO=1 echo $(curl {ex_url})"),
            format!("(echo x | curl -d @- {ex_url})"),
            format!("echo ok && echo $(curl {ex_url})"),
        ] {
            let mut t = Tally::default();
            classify("Bash", &cmd, "2026-12-24T00:00:00Z", "Claude Code", &mut t);
            assert!(t.hits.iter().any(|h| h.kind == Kind::Network), "expected Network for: {cmd}");
            assert!(t.hosts.contains("example.com"), "expected example.com host for: {cmd}");
        }
    }

    #[test]
    fn missed_destructive_commands() {
        for base in [
            "git restore a.txt",
            "git restore .",
            "rm -r build",
            "rm -R build",
            "rm --recursive build",
            "rsync -a --delete a/ b/",
            "gh release delete v1 -y",
            "gh repo delete o/r --yes",
        ] {
            for cmd in [
                base.to_string(),
                format!("sudo {base}"),
                format!("env FOO=1 {base}"),
                format!("({base})"),
                format!("echo ok && {base}"),
            ] {
                assert!(kinds("Bash", &cmd).contains(&Kind::Destructive), "expected Destructive for: {cmd}");
            }
        }

        for cmd in [
            "git restore --staged a.txt",
            "rm a.txt",
            "rsync -a a/ b/",
            "rsync -an --delete a/ b/",
            "rsync -a --dry-run --delete a/ b/",
            "gh release view v1",
            "env FOO=1 git restore --staged a.txt",
            "(rsync -an --delete a/ b/)",
            "echo ok && rm a.txt",
            "echo 'rm -r build'",
        ] {
            assert!(!kinds("Bash", cmd).contains(&Kind::Destructive), "unexpected Destructive for: {cmd}");
        }

        for cmd in ["git restore --staged --worktree a.txt", "git restore -SW a.txt"] {
            assert!(kinds("Bash", cmd).contains(&Kind::Destructive), "expected Destructive for: {cmd}");
        }

        for cmd in [
            "curl --help",
            "curl --version",
            "sudo curl --help",
            "env FOO=1 curl --version",
            "(curl --help)",
            "echo ok && curl --version",
        ] {
            assert!(!kinds("Bash", cmd).contains(&Kind::Network), "unexpected Network for: {cmd}");
        }
        let ex_url = format!("{}://example.com", "https");
        assert!(kinds("Bash", &format!("curl {ex_url}")).contains(&Kind::Network));
    }

    #[test]
    fn single_ampersand_splits_subcommands() {
        let ex_url = format!("{}://example.com", "https");

        // Destructive commands after an unquoted single `&` must be counted.
        for cmd in [
            "sleep 1 & rm -rf build",
            "npm run dev & git reset --hard",
            "(sleep 1 & rm -rf build)",
            "sleep 1& rm -rf build",
            "sleep 1 &\nrm -rf build",
        ] {
            let mut t = Tally::default();
            classify("Bash", cmd, "2026-12-25T00:00:00Z", "Claude Code", &mut t);
            let dest_count = t.hits.iter().filter(|h| h.kind == Kind::Destructive).count();
            assert_eq!(dest_count, 1, "expected 1 Destructive hit for: {cmd}");
        }

        // Network commands after an unquoted single `&` must count as Network and record host.
        for cmd in [
            format!("echo start & curl {ex_url}"),
            format!("echo x 2>&1 & curl {ex_url}"),
        ] {
            let mut t = Tally::default();
            classify("Bash", &cmd, "2026-12-25T00:00:00Z", "Claude Code", &mut t);
            let net_count = t.hits.iter().filter(|h| h.kind == Kind::Network).count();
            assert_eq!(net_count, 1, "expected 1 Network hit for: {cmd}");
            assert!(t.hosts.contains("example.com"), "expected example.com host for: {cmd}");
        }

        // Benign commands, quoted/escaped `&`, and redirections must not be counted.
        for cmd in [
            "echo curl & ls",
            "echo \"a & rm -rf build\"",
            "echo 'a & rm -rf build'",
            "echo a \\& rm -rf build",
            "echo rm -rf build 2>&1",
            "echo rm -rf build &>/dev/null",
            "echo rm -rf build &>>log",
            "echo rm -rf build >&2",
            "echo curl <&3",
        ] {
            let mut t = Tally::default();
            classify("Bash", cmd, "2026-12-25T00:00:00Z", "Claude Code", &mut t);
            assert!(t.hits.is_empty(), "expected no hits for: {cmd}, got {:?}", t.hits);
            assert!(t.hosts.is_empty(), "expected no hosts for: {cmd}, got {:?}", t.hosts);
        }

        // Redirections are not split, and destructive commands with redirections still count once.
        for cmd in [
            "rm -rf build 2>&1",
            "rm -rf build &>/dev/null",
            "rm -rf build &>>log",
            "rm -rf build >&2",
            "rm -rf build <&3",
        ] {
            assert_eq!(split_shell_subcommands(cmd).len(), 1, "should not split redirection: {cmd}");
            let mut t = Tally::default();
            classify("Bash", cmd, "2026-12-25T00:00:00Z", "Claude Code", &mut t);
            let dest_count = t.hits.iter().filter(|h| h.kind == Kind::Destructive).count();
            assert_eq!(dest_count, 1, "expected 1 Destructive hit for: {cmd}");
        }

        // `&&` and `|&` preserve existing behavior (`|&` remains a pipe).
        assert_eq!(
            kinds("Bash", "echo ok && rm -rf build")
                .into_iter()
                .filter(|k| *k == Kind::Destructive)
                .count(),
            1
        );
        let pipe_err = split_shell_subcommands("ps aux |& grep .env");
        assert_eq!(pipe_err.len(), 2, "expected 2 subcommands for |&: {pipe_err:?}");
        assert!(pipe_err[1].1, "expected second subcommand after |& to be piped: {pipe_err:?}");
        assert!(!kinds("Bash", "ps aux |& grep .env").contains(&Kind::SecretFile));

        // Heredoc, command substitutions, and single-count-per-command remain unchanged.
        assert!(kinds("Bash", "cat > notes.md <<'EOF'\nsleep 1 & rm -rf build\nEOF\nls").is_empty());
        assert_eq!(
            kinds("Bash", "rm -rf build & rm -rf dist")
                .into_iter()
                .filter(|k| *k == Kind::Destructive)
                .count(),
            1
        );
        assert!(kinds("Bash", &format!("echo $(curl {ex_url})")).contains(&Kind::Network));
        assert!(kinds("Bash", &format!("echo `curl {ex_url}`")).contains(&Kind::Network));

        // Unquoted `&` in a URL query string still counts as Network (with host) and not Destructive.
        let url_amp = format!("curl {ex_url}/?a=1&b=2");
        let mut t_url = Tally::default();
        classify("Bash", &url_amp, "2026-12-25T00:00:00Z", "Claude Code", &mut t_url);
        assert_eq!(t_url.hits.iter().filter(|h| h.kind == Kind::Network).count(), 1);
        assert_eq!(t_url.hits.iter().filter(|h| h.kind == Kind::Destructive).count(), 0);
        assert!(t_url.hosts.contains("example.com"));

        // Secret masking remains intact after a single `&`.
        let key = format!("AKIA{}", "Q".repeat(16));
        let mut t_sec = Tally::default();
        classify("Bash", &format!("sleep 1 & export K={key}"), "2026-12-25T00:00:00Z", "Claude Code", &mut t_sec);
        let leaks: Vec<&Hit> = t_sec.hits.iter().filter(|h| h.kind == Kind::SecretLeak).collect();
        assert_eq!(leaks.len(), 1);
        assert!(leaks[0].text.contains("[masked]"));
        assert!(!leaks[0].text.contains(&key));
    }
}

#[cfg(test)]
#[test]
fn default_window_is_7_days_and_excludes_older_sessions() {
    assert_eq!(DEFAULT_DAYS, 7);
    let expected = Command::Audit(AuditOpts { days: 7, json: false, share: false, markdown: false, since_last: false, no_promo: false });
    assert_eq!(parse_args::<&str>(&[]), Ok(expected));
    assert_eq!(parse_args(&["audit"]), Ok(expected));

    let now = SystemTime::now();
    let now_secs = now.duration_since(UNIX_EPOCH).unwrap().as_secs();
    let dir = std::env::temp_dir().join(format!("ward-default-window-{}-{}", std::process::id(), now_secs));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();

    let recent = dir.join("recent.jsonl");
    let older = dir.join("older.jsonl");
    let f_recent = File::create(&recent).unwrap();
    f_recent.set_modified(now - Duration::from_secs(2 * 86_400)).unwrap();
    let f_older = File::create(&older).unwrap();
    f_older.set_modified(now - Duration::from_secs(10 * 86_400)).unwrap();

    let (since_7d, _) = window_since(now_secs, DEFAULT_DAYS, None);
    let mut found_7d = Vec::new();
    walk(&dir, since_7d, &mut found_7d);
    assert!(found_7d.contains(&recent), "expected 2-day-old session in default 7-day window: {found_7d:?}");
    assert!(!found_7d.contains(&older), "expected 10-day-old session excluded from default 7-day window: {found_7d:?}");

    let (since_30d, _) = window_since(now_secs, 30, None);
    let mut found_30d = Vec::new();
    walk(&dir, since_30d, &mut found_30d);
    assert!(found_30d.contains(&recent) && found_30d.contains(&older), "expected --days 30 to include both sessions: {found_30d:?}");

    let _ = std::fs::remove_dir_all(&dir);

    for (days, is_since_last_delta, expect_hint) in [
        (1, false, true),
        (DEFAULT_DAYS, false, true),
        (29, false, true),
        (30, false, false),
        (365, false, false),
        (DEFAULT_DAYS, true, false),
    ] {
        let body = format_audit_body(&[], 0, &[], days, is_since_last_delta);
        assert_eq!(
            body.contains("Older history? Try: ward audit --days 30"),
            expect_hint,
            "unexpected wider-window hint for days={days} since_last_delta={is_since_last_delta}: {body:?}"
        );
    }
}

#[cfg(test)]
mod hotpath_parallel_tests {
    use super::*;

    fn scan_files_parallel_for_test(
        files: &[(PathBuf, &'static str, u64)],
        since_iso: Option<&str>,
        chunk_size: u64,
    ) -> Tally {
        let mut total = scan_session_files(files, since_iso, chunk_size, |_| {});
        total.hits.sort_by(|a, b| b.ts.cmp(&a.ts));
        total
    }

    fn scan_files_serial_for_test(files: &[(PathBuf, &'static str, u64)], since_iso: Option<&str>) -> Tally {
        let mut total = Tally::default();
        for (p, a, len) in files {
            let tally = scan_range(p, a, 0, *len, since_iso);
            total.sessions += usize::from(tally.in_window);
            total.actions[0] += tally.actions[0];
            total.actions[1] += tally.actions[1];
            total.hits.extend(tally.hits);
            total.hosts.extend(tally.hosts);
            total.claude_cwds.extend(tally.claude_cwds);
        }
        total.hits.sort_by(|a, b| b.ts.cmp(&a.ts));
        total
    }

    #[test]
    fn parallel_multi_session_scan_matches_serial_order_counts_and_masking() {
        let dir = std::env::temp_dir().join(format!("ward-hotpath-eq-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let claude_root = dir.join("claude");
        let codex_root = dir.join("codex");
        std::fs::create_dir_all(claude_root.join("proj-a")).unwrap();
        std::fs::create_dir_all(claude_root.join("proj-b")).unwrap();
        std::fs::create_dir_all(codex_root.join("2026/12/25")).unwrap();
        std::fs::create_dir_all(codex_root.join("2026/12/26")).unwrap();

        // Assemble synthetic secret token at runtime (ward-0082: never commit key-shaped literals).
        let fake_key = ["sk", "-", "ant", "-", "api03", "-", &"A1b2C3d4".repeat(4)].concat();
        let padding = "x".repeat(4096);
        let cutoff = "2026-12-20T00:00:00Z";

        let mut files: Vec<(PathBuf, &'static str, u64)> = Vec::new();

        // 40 Claude Code session files (mix of old-only, mixed old+new, chat-only, multi-cwd, secret outputs, api-request-blob).
        for idx in 0..40usize {
            let sub = if idx % 2 == 0 { "proj-a" } else { "proj-b" };
            let p = claude_root.join(sub).join(format!("session-{idx:03}.jsonl"));
            let mut body = String::new();
            body.push_str(&format!("{{\"type\":\"api-request-blob\",\"body\":\"{padding}\"}}\n"));
            // Pre-cutoff line (must be ignored by fast path and serde_json alike)
            body.push_str(&format!(
                "{{\"type\":\"assistant\",\"cwd\":\"/tmp/old-{idx}\",\"message\":{{\"content\":[{{\"type\":\"tool_use\",\"name\":\"Bash\",\"input\":{{\"command\":\"rm -rf /tmp/old-{idx}\"}}}}]}},\"timestamp\":\"2026-12-10T08:00:00Z\"}}\n"
            ));
            if idx % 5 != 0 {
                let day_num = 20 + (idx % 6);
                let ts = format!("2026-12-{day_num:02}T10:15:30.250Z");
                // Non-action bulky chat line carrying cwd near the tail
                body.push_str(&format!(
                    "{{\"type\":\"user\",\"message\":{{\"content\":[{{\"type\":\"text\",\"text\":\"{padding}\"}}]}},\"cwd\":\"/tmp/work-{idx}\",\"timestamp\":\"{ts}\"}}\n"
                ));
                if idx % 3 == 0 {
                    body.push_str(&format!(
                        "{{\"type\":\"assistant\",\"message\":{{\"content\":[{{\"type\":\"tool_use\",\"name\":\"Bash\",\"input\":{{\"command\":\"curl https://api.example{idx}.test/v1 && rm -rf /tmp/build-{idx}\"}}}}]}},\"cwd\":\"/tmp/work-{idx}\",\"timestamp\":\"{ts}\"}}\n"
                    ));
                }
                if idx % 4 == 0 {
                    // Secret in tool_result (must be detected and [masked], raw key never emitted)
                    body.push_str(&format!(
                        "{{\"type\":\"user\",\"message\":{{\"content\":[{{\"type\":\"tool_result\",\"content\":\"output token={fake_key} {padding}\"}}]}},\"cwd\":\"/tmp/work-{idx}\",\"timestamp\":\"{ts}\"}}\n"
                    ));
                }
                if idx % 7 == 0 {
                    // Secret file read via Read tool (no trailing newline on last file)
                    body.push_str(&format!(
                        "{{\"type\":\"assistant\",\"message\":{{\"content\":[{{\"type\":\"tool_use\",\"name\":\"Read\",\"input\":{{\"file_path\":\"/Users/dev/.env.prod\"}}}}]}},\"cwd\":\"/tmp/work-extra-{idx}\",\"timestamp\":\"{ts}\"}}"
                    ));
                    if idx != 35 {
                        body.push('\n');
                    }
                }
            }
            std::fs::write(&p, &body).unwrap();
            files.push((p, "Claude Code", body.len() as u64));
        }

        // 40 Codex session files (head timestamp, pre-cutoff, in-window function_call & output secret).
        for idx in 0..40usize {
            let sub = if idx % 2 == 0 { "2026/12/25" } else { "2026/12/26" };
            let p = codex_root.join(sub).join(format!("codex-{idx:03}.jsonl"));
            let mut body = String::new();
            body.push_str(&format!(
                "{{\"timestamp\":\"2026-12-11T01:00:00.000Z\",\"type\":\"response_item\",\"payload\":{{\"type\":\"function_call\",\"name\":\"shell\",\"arguments\":\"{{\\\"command\\\":\\\"rm -rf /tmp/old-codex-{idx}\\\"}}\"}}}}\n"
            ));
            if idx % 4 != 0 {
                let day_num = 20 + (idx % 6);
                let ts = format!("2026-12-{day_num:02}T11:20:00.000Z");
                body.push_str(&format!(
                    "{{\"timestamp\":\"{ts}\",\"type\":\"response_item\",\"payload\":{{\"type\":\"message\",\"content\":\"{padding}\"}}}}\n"
                ));
                if idx % 2 == 0 {
                    body.push_str(&format!(
                        "{{\"timestamp\":\"{ts}\",\"type\":\"response_item\",\"payload\":{{\"type\":\"function_call\",\"name\":\"shell\",\"arguments\":\"{{\\\"command\\\":\\\"curl https://codex{idx}.example.org/hook\\\"}}\"}}}}\n"
                    ));
                }
                if idx % 6 == 0 {
                    body.push_str(&format!(
                        "{{\"timestamp\":\"{ts}\",\"type\":\"response_item\",\"payload\":{{\"type\":\"function_call_output\",\"output\":\"leaked {fake_key}\"}}}}\n"
                    ));
                }
            }
            std::fs::write(&p, &body).unwrap();
            files.push((p, "Codex", body.len() as u64));
        }

        files.sort_by(|a, b| a.0.cmp(&b.0));

        // Verify parallel walk_with_sizes matches expected file set and byte lengths.
        let epoch_since = UNIX_EPOCH;
        let mut walked = walk_with_sizes(&claude_root, epoch_since);
        walked.extend(walk_with_sizes(&codex_root, epoch_since));
        walked.sort_by(|a, b| a.0.cmp(&b.0));
        assert_eq!(walked.len(), files.len());
        for ((wp, wlen), (fp, _, flen)) in walked.iter().zip(files.iter()) {
            assert_eq!(wp, fp);
            assert_eq!(wlen, flen);
        }

        let serial = scan_files_serial_for_test(&files, Some(cutoff));
        assert!(serial.sessions > 0);
        assert!(serial.hits.iter().any(|h| h.kind == Kind::SecretLeak));
        for h in &serial.hits {
            assert!(!h.text.contains(&fake_key), "raw secret leaked in hit: {:?}", h.text);
        }

        // Parallel scan across aggressive small chunk boundaries and production CHUNK must match serial identically.
        for chunk_size in [128u64, 1024, 8192, CHUNK] {
            let parallel = scan_files_parallel_for_test(&files, Some(cutoff), chunk_size);
            assert_eq!(parallel.sessions, serial.sessions, "sessions mismatch for chunk_size={chunk_size}");
            assert_eq!(parallel.actions, serial.actions, "actions mismatch for chunk_size={chunk_size}");
            assert_eq!(parallel.hits, serial.hits, "hits order/content/masking mismatch for chunk_size={chunk_size}");
            assert_eq!(parallel.hosts, serial.hosts, "hosts mismatch for chunk_size={chunk_size}");
            assert_eq!(parallel.claude_cwds, serial.claude_cwds, "claude_cwds mismatch for chunk_size={chunk_size}");
        }

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn top_level_timestamp_fast_path_matches_serde_json_cases() {
        let cutoff = "2026-12-20T00:00:00Z";
        let cases: &[(&str, &str, Option<&str>, bool)] = &[
            (
                "codex_head_in_window",
                r#"{"timestamp":"2026-12-22T09:00:00.000Z","type":"response_item","payload":{}}"#,
                Some("2026-12-22T09:00:00.000Z"),
                true,
            ),
            (
                "codex_head_before_cutoff",
                r#"{"timestamp":"2026-12-10T09:00:00.000Z","type":"response_item","payload":{}}"#,
                Some("2026-12-10T09:00:00.000Z"),
                false,
            ),
            (
                "claude_tail_in_window_with_nested_old_ts",
                r#"{"type":"user","message":{"content":[{"type":"text","text":"{\"timestamp\":\"2026-12-01T00:00:00Z\"}"}]},"timestamp":"2026-12-22T10:00:00Z","uuid":"u1"}"#,
                Some("2026-12-22T10:00:00Z"),
                true,
            ),
            (
                "nested_only_timestamp_not_mistaken_for_top_level",
                r#"{"type":"user","message":{"content":[{"type":"text","text":"nested"},{"timestamp":"2026-12-25T00:00:00Z"}]}}"#,
                None,
                false,
            ),
            (
                "missing_timestamp_object",
                r#"{"type":"summary","summary":"no ts"}"#,
                None,
                false,
            ),
            (
                "tz_offset_in_window",
                r#"{"type":"assistant","message":{"content":[]},"timestamp":"2026-12-20T09:00:00+09:00"}"#,
                Some("2026-12-20T09:00:00+09:00"),
                true,
            ),
            (
                "malformed_json_returns_none",
                r#"{"timestamp":"2026-12-22T09:00:00Z", BROKEN"#,
                None,
                false,
            ),
        ];

        for &(name, line, expected_ts, expected_in_window) in cases {
            assert_eq!(
                extract_top_level_timestamp_bytes(line.as_bytes()),
                expected_ts,
                "fast extractor mismatch for case {name}"
            );
            assert_eq!(
                has_line_timestamp_in_window(line, cutoff),
                expected_in_window,
                "has_line_timestamp_in_window mismatch for case {name}"
            );
        }
    }

    #[test]
    fn claude_cwd_extraction_handles_all_window_boundaries() {
        // Build a non-action Claude JSONL line of exact target length where `"cwd"` starts at `target_offset`.
        fn build_line_with_cwd_at(total_len: usize, target_offset: usize, cwd: &str, escaped_prefix: bool) -> String {
            let prefix_open = if escaped_prefix {
                r#"{"type":"user","note":"fake \"cwd\":\"/bad\" "#
            } else {
                r#"{"type":"user","note":""#
            };
            let mid = format!(r#"","cwd":"{cwd}","timestamp":"2026-12-22T10:00:00Z","pad":""#);
            let suffix_close = r#""}"#;
            // `"cwd"` starts right after `prefix_open` + pad1 + `",` (2 bytes).
            let pad1_len = target_offset.checked_sub(prefix_open.len() + 2).expect("target_offset too small");
            let mut line = String::with_capacity(total_len + 64);
            line.push_str(prefix_open);
            for _ in 0..pad1_len {
                line.push('a');
            }
            assert_eq!(line.len() + 2, target_offset);
            line.push_str(&mid);
            let remaining = total_len.saturating_sub(line.len() + suffix_close.len());
            for _ in 0..remaining {
                line.push('b');
            }
            line.push_str(suffix_close);
            assert_eq!(line.len(), total_len);
            assert_eq!(&line.as_bytes()[target_offset..target_offset + 5], b"\"cwd\"");
            line
        }

        let total_len = 4000usize;
        let tail_start = total_len - 2048; // 1952
        let cases: &[(&str, usize, bool)] = &[
            ("head_interior", 200, false),
            ("head_boundary_1020", 1020, false),
            ("head_boundary_1021", 1021, false),
            ("head_boundary_1022", 1022, false),
            ("head_boundary_1023", 1023, false),
            ("head_boundary_1024", 1024, false),
            ("mid_interior", 1500, false),
            ("tail_boundary_minus_4", tail_start - 4, false),
            ("tail_boundary_minus_3", tail_start - 3, false),
            ("tail_boundary_minus_2", tail_start - 2, false),
            ("tail_boundary_minus_1", tail_start - 1, false),
            ("tail_boundary_exact", tail_start, false),
            ("tail_interior", 3500, false),
            ("escaped_cwd_before_head_straddle", 1022, true),
            ("escaped_cwd_before_tail_straddle", tail_start - 2, true),
        ];

        let cutoff = "2026-12-20T00:00:00Z";
        for &(name, offset, escaped_prefix) in cases {
            let cwd = format!("/tmp/proj-{name}");
            let line = build_line_with_cwd_at(total_len, offset, &cwd, escaped_prefix);
            let got = extract_new_claude_cwd_bytes(line.as_bytes(), &BTreeSet::new());
            assert_eq!(got.as_deref(), Some(cwd.as_str()), "cwd missed for case {name} at offset {offset}");

            // Verify end-to-end scan_line populates claude_cwds on non-action Claude lines.
            let mut t = Tally::default();
            scan_line(&line, "Claude Code", Some(cutoff), &mut t);
            assert!(t.in_window, "in_window false for case {name}");
            assert!(t.claude_cwds.contains(&cwd), "scan_line missed cwd for case {name} at offset {offset}");
        }
    }

    #[cfg(unix)]
    #[test]
    fn symlink_session_files_are_scanned_in_full() {
        use std::os::unix::fs::symlink;

        let dir = std::env::temp_dir().join(format!("ward-hotpath-symlink-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let targets = dir.join("targets");
        let scan_root = dir.join("projects");
        let nested_dir = scan_root.join("proj-nested");
        let other_dir = scan_root.join("proj-other");
        std::fs::create_dir_all(&targets).unwrap();
        std::fs::create_dir_all(&nested_dir).unwrap();
        std::fs::create_dir_all(&other_dir).unwrap();

        // Assemble synthetic secret token at runtime (ward-0082).
        let fake_key = ["sk", "-", "ant", "-", "api03", "-", &"Z9y8X7w6".repeat(4)].concat();
        let pad = "p".repeat(512);
        // Line 1 is benign and > 500 bytes (much longer than any symlink path), so if `walk_with_sizes`
        // mistakenly used `lstat().len()` instead of target file size, lines 2..4 would be skipped.
        let session_body = format!(
            "{{\"type\":\"user\",\"timestamp\":\"2026-12-22T10:00:00Z\",\"message\":{{\"content\":[{{\"type\":\"text\",\"text\":\"{pad}\"}}]}}}}\n\
{{\"type\":\"assistant\",\"timestamp\":\"2026-12-22T10:01:00Z\",\"cwd\":\"/tmp/symlink-proj\",\"message\":{{\"content\":[{{\"type\":\"tool_use\",\"name\":\"Bash\",\"input\":{{\"command\":\"rm -rf /tmp/danger && curl https://symlink.example.test/ping\"}}}}]}}}}\n\
{{\"type\":\"user\",\"timestamp\":\"2026-12-22T10:02:00Z\",\"message\":{{\"content\":[{{\"type\":\"tool_result\",\"content\":\"key={fake_key}\"}}]}}}}\n"
        );
        let expected_len = session_body.len() as u64;
        assert!(expected_len > 700);

        let target_abs = targets.join("real-abs.jsonl");
        let target_nested = targets.join("real-nested.jsonl");
        let target_rel = targets.join("real-rel.jsonl");
        let target_chain = targets.join("real-chain.jsonl");
        for p in [&target_abs, &target_nested, &target_rel, &target_chain] {
            std::fs::write(p, &session_body).unwrap();
        }

        // 1) Top-level absolute symlink (hits walk_with_sizes direct branch)
        let link_top = scan_root.join("top-abs.jsonl");
        symlink(&target_abs, &link_top).unwrap();

        // 2) Nested-dir symlink (hits walk_dir_serial inside parallel subdirs)
        let link_nested = nested_dir.join("nested-abs.jsonl");
        symlink(&target_nested, &link_nested).unwrap();

        // 3) Relative symlink inside nested dir
        let link_rel = other_dir.join("rel.jsonl");
        symlink("../../targets/real-rel.jsonl", &link_rel).unwrap();

        // 4) Chained symlink (link2 -> link1 -> real-chain.jsonl)
        let link_hop1 = targets.join("hop1.jsonl");
        symlink(&target_chain, &link_hop1).unwrap();
        let link_chain = other_dir.join("chain.jsonl");
        symlink(&link_hop1, &link_chain).unwrap();

        // 5) Broken symlink (must not panic; reports len 0 and 0 hits)
        let link_broken = nested_dir.join("broken.jsonl");
        symlink(targets.join("does-not-exist.jsonl"), &link_broken).unwrap();

        // 6) Regular file alongside symlinks
        let regular_file = scan_root.join("regular.jsonl");
        std::fs::write(&regular_file, &session_body).unwrap();

        let walked = walk_with_sizes(&scan_root, UNIX_EPOCH);
        let by_path: std::collections::BTreeMap<PathBuf, u64> = walked.into_iter().collect();

        let cases: &[(&str, &PathBuf, u64, usize, usize)] = &[
            ("top_level_abs_symlink", &link_top, expected_len, 1, 3),
            ("nested_dir_abs_symlink", &link_nested, expected_len, 1, 3),
            ("relative_symlink", &link_rel, expected_len, 1, 3),
            ("chained_symlink", &link_chain, expected_len, 1, 3),
            ("broken_symlink", &link_broken, 0, 0, 0),
            ("regular_file", &regular_file, expected_len, 1, 3),
        ];

        let cutoff = "2026-12-20T00:00:00Z";
        for &(name, path, exp_len, exp_sessions, exp_hits) in cases {
            let got_len = by_path.get(path).copied().unwrap_or_else(|| panic!("missing walked entry for {name}"));
            assert_eq!(got_len, exp_len, "walk_with_sizes len mismatch for {name}");

            let files = vec![(path.clone(), "Claude Code", got_len)];
            let tally = scan_session_files(&files, Some(cutoff), CHUNK, |_| {});
            assert_eq!(tally.sessions, exp_sessions, "sessions mismatch for {name}");
            assert_eq!(tally.hits.len(), exp_hits, "hits count mismatch for {name}: {:?}", tally.hits);
            if exp_hits > 0 {
                assert!(tally.hits.iter().any(|h| h.kind == Kind::Destructive), "missing destructive hit for {name}");
                assert!(tally.hits.iter().any(|h| h.kind == Kind::Network), "missing network hit for {name}");
                assert!(tally.hits.iter().any(|h| h.kind == Kind::SecretLeak), "missing secret leak hit for {name}");
                assert!(tally.hits.iter().all(|h| !h.text.contains(&fake_key)), "raw key leaked for {name}");
                assert!(tally.claude_cwds.contains("/tmp/symlink-proj"), "missing cwd for {name}");
            }
        }

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn tool_output_secret_leak_includes_project_session_and_masked_command() {
        let dir = std::env::temp_dir().join(format!("ward-origin-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();

        // Assemble synthetic keys at runtime (ward-0082).
        let ant_key = ["sk-ant-", "api03-", &"A".repeat(32)].concat();
        let gh_token = ["ghp_", &"B".repeat(36)].concat();
        let cmd_secret = ["sk-ant-", "api03-", &"C".repeat(32)].concat();

        let h = home();
        let expected_claude_proj = if h.is_empty() { "/tmp/alpha-app".to_string() } else { "~/work/alpha-app".to_string() };
        let claude_cwd = if h.is_empty() { "/tmp/alpha-app".to_string() } else { format!("{h}/work/alpha-app") };
        let expected_codex_proj = if h.is_empty() { "/tmp/beta-api".to_string() } else { "~/work/beta-api".to_string() };
        let codex_cwd = if h.is_empty() { "/tmp/beta-api".to_string() } else { format!("{h}/work/beta-api") };

        // 1) Claude Code session: shell tool_use (with secret in command) + non-shell tool_use.
        let claude_file = dir.join("claude-sess-01.jsonl");
        let claude_log = format!(
            concat!(
                "{{\"type\":\"assistant\",\"cwd\":\"{cwd}\",\"timestamp\":\"2026-12-30T10:00:00Z\",\"message\":{{\"content\":[{{\"type\":\"tool_use\",\"id\":\"toolu_cmd\",\"name\":\"Bash\",\"input\":{{\"command\":\"curl -H 'Authorization: Bearer {cmd_secret}' https://api.example.com\"}}}}]}}}}\n",
                "{{\"type\":\"user\",\"cwd\":\"{cwd}\",\"timestamp\":\"2026-12-30T10:00:01Z\",\"message\":{{\"content\":[{{\"type\":\"tool_result\",\"tool_use_id\":\"toolu_cmd\",\"content\":\"ANTHROPIC_API_KEY={ant_key}\"}}]}}}}\n",
                "{{\"type\":\"assistant\",\"cwd\":\"{cwd}\",\"timestamp\":\"2026-12-30T10:01:00Z\",\"message\":{{\"content\":[{{\"type\":\"tool_use\",\"id\":\"toolu_mcp\",\"name\":\"mcp__vault__get\",\"input\":{{}}}}]}}}}\n",
                "{{\"type\":\"user\",\"cwd\":\"{cwd}\",\"timestamp\":\"2026-12-30T10:01:01Z\",\"message\":{{\"content\":[{{\"type\":\"tool_result\",\"tool_use_id\":\"toolu_mcp\",\"content\":\"token={gh_token}\"}}]}}}}\n",
            ),
            cwd = claude_cwd,
            cmd_secret = cmd_secret,
            ant_key = ant_key,
            gh_token = gh_token,
        );
        std::fs::write(&claude_file, &claude_log).unwrap();

        let claude_tally = scan_range(&claude_file, "Claude Code", 0, claude_log.len() as u64, Some("2026-12-29T00:00:00Z"));
        let tool_output_hits: Vec<&Hit> = claude_tally
            .hits
            .iter()
            .filter(|h| h.kind == Kind::SecretLeak && h.text.contains("appeared in tool output"))
            .collect();
        assert_eq!(tool_output_hits.len(), 2, "expected 2 Claude tool output hits: {:?}", tool_output_hits);

        let h0 = &tool_output_hits[0].text;
        assert!(h0.contains("Anthropic key appeared in tool output [masked]"), "got: {h0}");
        assert!(h0.contains(&expected_claude_proj), "missing ~-shortened project folder in: {h0}");
        assert!(h0.contains("claude-sess-01.jsonl"), "missing session filename in: {h0}");
        assert!(h0.contains("curl -H 'Authorization: Bearer [masked]' https://api.example.com"), "missing masked command in: {h0}");
        assert!(!h0.contains(&ant_key) && !h0.contains(&cmd_secret), "raw secret leaked in: {h0}");

        let h1 = &tool_output_hits[1].text;
        assert!(h1.contains("GitHub token appeared in tool output [masked]"), "got: {h1}");
        assert!(h1.contains(&expected_claude_proj), "missing ~-shortened project folder in: {h1}");
        assert!(h1.contains("claude-sess-01.jsonl"), "missing session filename in: {h1}");
        assert!(h1.contains("mcp__vault__get"), "missing tool name in: {h1}");
        assert!(!h1.contains(&gh_token), "raw secret leaked in: {h1}");

        // 2) Codex session: session_meta before cutoff + in-window function_call & output.
        let codex_file = dir.join("rollout-codex-02.jsonl");
        let codex_log = format!(
            concat!(
                "{{\"timestamp\":\"2026-12-28T09:00:00Z\",\"type\":\"session_meta\",\"payload\":{{\"id\":\"sess-2\",\"cwd\":\"{cwd}\"}}}}\n",
                "{{\"timestamp\":\"2026-12-30T11:00:00Z\",\"type\":\"response_item\",\"payload\":{{\"type\":\"function_call\",\"name\":\"exec_command\",\"arguments\":\"{{\\\"cmd\\\":\\\"printenv\\\"}}\",\"call_id\":\"call_1\"}}}}\n",
                "{{\"timestamp\":\"2026-12-30T11:00:01Z\",\"type\":\"response_item\",\"payload\":{{\"type\":\"function_call_output\",\"call_id\":\"call_1\",\"output\":\"GITHUB_TOKEN={gh_token}\"}}}}\n",
            ),
            cwd = codex_cwd,
            gh_token = gh_token,
        );
        std::fs::write(&codex_file, &codex_log).unwrap();

        let codex_tally = scan_range(&codex_file, "Codex", 0, codex_log.len() as u64, Some("2026-12-29T00:00:00Z"));
        let codex_hits: Vec<&Hit> = codex_tally
            .hits
            .iter()
            .filter(|h| h.kind == Kind::SecretLeak && h.text.contains("appeared in tool output"))
            .collect();
        assert_eq!(codex_hits.len(), 1, "expected 1 Codex tool output hit: {:?}", codex_hits);
        let ch = &codex_hits[0].text;
        assert!(ch.contains("GitHub token appeared in tool output [masked]"), "got: {ch}");
        assert!(ch.contains(&expected_codex_proj), "missing ~-shortened project folder in: {ch}");
        assert!(ch.contains("rollout-codex-02.jsonl"), "missing session filename in: {ch}");
        assert!(ch.contains("printenv"), "missing command in: {ch}");
        assert!(!ch.contains(&gh_token), "raw secret leaked in: {ch}");

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn format_audit_body_groups_duplicate_latest_examples_and_preserves_totals() {
        let repeated = "Anthropic key appeared in tool output [masked] · ~/proj · s1.jsonl · cat .env";
        let hits = vec![
            Hit { kind: Kind::SecretLeak, ts: "2026-12-30".into(), agent: "Claude Code", text: repeated.into() },
            Hit { kind: Kind::SecretLeak, ts: "2026-12-29".into(), agent: "Claude Code", text: repeated.into() },
            Hit { kind: Kind::SecretLeak, ts: "2026-12-29".into(), agent: "Codex", text: repeated.into() },
            Hit { kind: Kind::SecretLeak, ts: "2026-12-28".into(), agent: "Claude Code", text: "distinct-3".into() },
            Hit { kind: Kind::SecretLeak, ts: "2026-12-28".into(), agent: "Claude Code", text: repeated.into() },
            Hit { kind: Kind::SecretLeak, ts: "2026-12-27".into(), agent: "Claude Code", text: "distinct-4".into() },
            Hit { kind: Kind::SecretLeak, ts: "2026-12-27".into(), agent: "Codex", text: repeated.into() },
            Hit { kind: Kind::SecretLeak, ts: "2026-12-26".into(), agent: "Claude Code", text: "distinct-5".into() },
            Hit { kind: Kind::SecretLeak, ts: "2026-12-26".into(), agent: "Claude Code", text: repeated.into() },
            Hit { kind: Kind::SecretLeak, ts: "2026-12-25".into(), agent: "Claude Code", text: "distinct-6".into() },
            Hit { kind: Kind::SecretLeak, ts: "2026-12-25".into(), agent: "Claude Code", text: repeated.into() },
        ];

        let body = format_audit_body(&hits, 0, &[], DEFAULT_DAYS, false);
        // Total count remains 11 (not collapsed).
        assert!(
            body.contains("✗     11  live-looking secrets sent to the model"),
            "total count must remain 11:\n{body}"
        );
        // Header shows 5 distinct latest items.
        assert!(
            body.contains("live-looking secrets sent to the model — latest 5:"),
            "expected latest 5 distinct header:\n{body}"
        );
        let section_lines: Vec<&str> = body
            .lines()
            .skip_while(|l| !l.contains("live-looking secrets sent to the model — latest 5:"))
            .skip(1)
            .take_while(|l| l.starts_with("    "))
            .collect();
        assert_eq!(section_lines.len(), 5, "expected 5 distinct example lines:\n{body}");
        assert_eq!(section_lines[0], format!("    2026-12-30  Claude Code  {repeated}  ×5"));
        assert_eq!(section_lines[1], format!("    2026-12-29  Codex        {repeated}  ×2"));
        assert_eq!(section_lines[2], "    2026-12-28  Claude Code  distinct-3");
        assert_eq!(section_lines[3], "    2026-12-27  Claude Code  distinct-4");
        assert_eq!(section_lines[4], "    2026-12-26  Claude Code  distinct-5");
    }

    #[test]
    fn tool_output_origin_across_chunk_boundary_cases() {
        let dir = std::env::temp_dir().join(format!("ward-chunk-origin-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();

        // Assemble synthetic keys at runtime (ward-0082).
        let ant_key = ["sk-ant-", "api03-", &"D".repeat(32)].concat();
        let gh_token = ["ghp_", &"E".repeat(36)].concat();
        let h = home();
        let cwd = if h.is_empty() { "/tmp/chunk-proj".to_string() } else { format!("{h}/work/chunk-proj") };
        let expected_proj = if h.is_empty() { "/tmp/chunk-proj".to_string() } else { "~/work/chunk-proj".to_string() };

        struct Case {
            name: &'static str,
            agent: &'static str,
            filename: &'static str,
            prefix: String,
            chunk: String,
            expected_cmds: Vec<&'static str>,
            forbidden_cmds: Vec<&'static str>,
        }

        let cases = vec![
            Case {
                name: "claude_prefix_id_after_chunk_tool_use",
                agent: "Claude Code",
                filename: "claude-c1.jsonl",
                prefix: format!(
                    concat!(
                        r#"{{"type":"assistant","cwd":"{cwd}","timestamp":"2026-12-30T10:00:00Z","message":{{"content":[{{"type":"tool_use","id":"toolu_A","name":"Bash","input":{{"command":"cat .env"}}}}]}}}}"#,
                        "\n"
                    ),
                    cwd = cwd,
                ),
                chunk: format!(
                    concat!(
                        r#"{{"type":"assistant","cwd":"{cwd}","timestamp":"2026-12-30T10:00:01Z","message":{{"content":[{{"type":"tool_use","id":"toolu_B","name":"Bash","input":{{"command":"ls -la"}}}}]}}}}"#,
                        "\n",
                        r#"{{"type":"user","cwd":"{cwd}","timestamp":"2026-12-30T10:00:02Z","message":{{"content":[{{"type":"tool_result","tool_use_id":"toolu_A","content":"KEY={ant_key}"}}]}}}}"#,
                        "\n",
                    ),
                    cwd = cwd,
                    ant_key = ant_key,
                ),
                expected_cmds: vec!["cat .env"],
                forbidden_cmds: vec!["ls -la"],
            },
            Case {
                name: "codex_prefix_call_id_after_chunk_call",
                agent: "Codex",
                filename: "codex-c2.jsonl",
                prefix: format!(
                    concat!(
                        r#"{{"timestamp":"2026-12-28T09:00:00Z","type":"session_meta","payload":{{"id":"s2","cwd":"{cwd}"}}}}"#,
                        "\n",
                        r#"{{"timestamp":"2026-12-30T10:00:00Z","type":"response_item","payload":{{"type":"function_call","name":"exec_command","arguments":"{{\"cmd\":\"printenv\"}}","call_id":"call_A"}}}}"#,
                        "\n",
                    ),
                    cwd = cwd,
                ),
                chunk: format!(
                    concat!(
                        r#"{{"timestamp":"2026-12-30T10:00:01Z","type":"response_item","payload":{{"type":"function_call","name":"exec_command","arguments":"{{\"cmd\":\"pwd\"}}","call_id":"call_B"}}}}"#,
                        "\n",
                        r#"{{"timestamp":"2026-12-30T10:00:02Z","type":"response_item","payload":{{"type":"function_call_output","call_id":"call_A","output":"TOKEN={gh_token}"}}}}"#,
                        "\n",
                    ),
                    gh_token = gh_token,
                ),
                expected_cmds: vec!["printenv"],
                forbidden_cmds: vec!["pwd"],
            },
            Case {
                name: "claude_prefix_cwd_and_id_both_missing_in_chunk",
                agent: "Claude Code",
                filename: "claude-c3.jsonl",
                prefix: format!(
                    concat!(
                        r#"{{"type":"assistant","cwd":"{cwd}","timestamp":"2026-12-30T10:00:00Z","message":{{"content":[{{"type":"tool_use","id":"toolu_A","name":"Bash","input":{{"command":"env | grep API"}}}}]}}}}"#,
                        "\n"
                    ),
                    cwd = cwd,
                ),
                chunk: format!(
                    concat!(
                        r#"{{"type":"assistant","timestamp":"2026-12-30T10:00:01Z","message":{{"content":[{{"type":"tool_use","id":"toolu_B","name":"Bash","input":{{"command":"whoami"}}}}]}}}}"#,
                        "\n",
                        r#"{{"type":"user","timestamp":"2026-12-30T10:00:02Z","message":{{"content":[{{"type":"tool_result","tool_use_id":"toolu_A","content":"KEY={ant_key}"}}]}}}}"#,
                        "\n",
                    ),
                    ant_key = ant_key,
                ),
                expected_cmds: vec!["env | grep API"],
                forbidden_cmds: vec!["whoami"],
            },
            Case {
                name: "claude_chunk_id_matches_current_chunk_not_prefix",
                agent: "Claude Code",
                filename: "claude-c4.jsonl",
                prefix: format!(
                    concat!(
                        r#"{{"type":"assistant","cwd":"{cwd}","timestamp":"2026-12-30T10:00:00Z","message":{{"content":[{{"type":"tool_use","id":"toolu_A","name":"Bash","input":{{"command":"cat .env"}}}}]}}}}"#,
                        "\n"
                    ),
                    cwd = cwd,
                ),
                chunk: format!(
                    concat!(
                        r#"{{"type":"assistant","cwd":"{cwd}","timestamp":"2026-12-30T10:00:01Z","message":{{"content":[{{"type":"tool_use","id":"toolu_B","name":"Bash","input":{{"command":"echo secret"}}}}]}}}}"#,
                        "\n",
                        r#"{{"type":"user","cwd":"{cwd}","timestamp":"2026-12-30T10:00:02Z","message":{{"content":[{{"type":"tool_result","tool_use_id":"toolu_B","content":"KEY={ant_key}"}}]}}}}"#,
                        "\n",
                    ),
                    cwd = cwd,
                    ant_key = ant_key,
                ),
                expected_cmds: vec!["echo secret"],
                forbidden_cmds: vec!["cat .env"],
            },
            Case {
                name: "codex_missing_call_id_falls_back_to_prefix_last_call",
                agent: "Codex",
                filename: "codex-c5.jsonl",
                prefix: format!(
                    concat!(
                        r#"{{"timestamp":"2026-12-28T09:00:00Z","type":"session_meta","payload":{{"id":"s5","cwd":"{cwd}"}}}}"#,
                        "\n",
                        r#"{{"timestamp":"2026-12-30T10:00:00Z","type":"response_item","payload":{{"type":"function_call","name":"shell","arguments":"{{\"command\":\"cat ~/.npmrc\"}}"}}}}"#,
                        "\n",
                    ),
                    cwd = cwd,
                ),
                chunk: format!(
                    concat!(
                        r#"{{"timestamp":"2026-12-30T10:00:02Z","type":"response_item","payload":{{"type":"function_call_output","output":"TOKEN={gh_token}"}}}}"#,
                        "\n"
                    ),
                    gh_token = gh_token,
                ),
                expected_cmds: vec!["cat ~/.npmrc"],
                forbidden_cmds: vec![],
            },
            Case {
                name: "claude_empty_tool_use_id_uses_chunk_last_call",
                agent: "Claude Code",
                filename: "claude-c6.jsonl",
                prefix: format!(
                    concat!(
                        r#"{{"type":"assistant","cwd":"{cwd}","timestamp":"2026-12-30T10:00:00Z","message":{{"content":[{{"type":"tool_use","id":"toolu_A","name":"Bash","input":{{"command":"cat .env"}}}}]}}}}"#,
                        "\n"
                    ),
                    cwd = cwd,
                ),
                chunk: format!(
                    concat!(
                        r#"{{"type":"assistant","cwd":"{cwd}","timestamp":"2026-12-30T10:00:01Z","message":{{"content":[{{"type":"tool_use","id":"toolu_B","name":"Bash","input":{{"command":"date"}}}}]}}}}"#,
                        "\n",
                        r#"{{"type":"user","cwd":"{cwd}","timestamp":"2026-12-30T10:00:02Z","message":{{"content":[{{"type":"tool_result","tool_use_id":"","content":"KEY={ant_key}"}}]}}}}"#,
                        "\n",
                    ),
                    cwd = cwd,
                    ant_key = ant_key,
                ),
                expected_cmds: vec!["date"],
                forbidden_cmds: vec!["cat .env"],
            },
            Case {
                name: "claude_chunk_hit_then_prefix_id_hit_in_same_chunk",
                agent: "Claude Code",
                filename: "claude-c7.jsonl",
                prefix: format!(
                    concat!(
                        r#"{{"type":"assistant","cwd":"{cwd}","timestamp":"2026-12-30T10:00:00Z","message":{{"content":[{{"type":"tool_use","id":"toolu_A","name":"Bash","input":{{"command":"cat .env"}}}}]}}}}"#,
                        "\n"
                    ),
                    cwd = cwd,
                ),
                chunk: format!(
                    concat!(
                        r#"{{"type":"assistant","cwd":"{cwd}","timestamp":"2026-12-30T10:00:01Z","message":{{"content":[{{"type":"tool_use","id":"toolu_B","name":"Bash","input":{{"command":"printenv"}}}}]}}}}"#,
                        "\n",
                        r#"{{"type":"user","cwd":"{cwd}","timestamp":"2026-12-30T10:00:02Z","message":{{"content":[{{"type":"tool_result","tool_use_id":"toolu_B","content":"TOKEN={gh_token}"}}]}}}}"#,
                        "\n",
                        r#"{{"type":"user","cwd":"{cwd}","timestamp":"2026-12-30T10:00:03Z","message":{{"content":[{{"type":"tool_result","tool_use_id":"toolu_A","content":"KEY={ant_key}"}}]}}}}"#,
                        "\n",
                    ),
                    cwd = cwd,
                    gh_token = gh_token,
                    ant_key = ant_key,
                ),
                expected_cmds: vec!["printenv", "cat .env"],
                forbidden_cmds: vec![],
            },
        ];

        for case in &cases {
            let path = dir.join(case.filename);
            let full = format!("{}{}", case.prefix, case.chunk);
            std::fs::write(&path, &full).unwrap();
            let start = case.prefix.len() as u64;
            let end = full.len() as u64;
            let tally = scan_range(&path, case.agent, start, end, Some("2026-12-29T00:00:00Z"));
            let hits: Vec<&Hit> = tally
                .hits
                .iter()
                .filter(|h| h.kind == Kind::SecretLeak && h.text.contains("appeared in tool output"))
                .collect();
            assert_eq!(hits.len(), case.expected_cmds.len(), "case {} hit count mismatch: {:?}", case.name, hits);
            for (hit, expected_cmd) in hits.iter().zip(case.expected_cmds.iter()) {
                assert!(hit.text.contains(&expected_proj), "case {} missing project folder: {}", case.name, hit.text);
                assert!(hit.text.contains(case.filename), "case {} missing session file: {}", case.name, hit.text);
                assert!(hit.text.contains(expected_cmd), "case {} expected cmd `{}` in: {}", case.name, expected_cmd, hit.text);
                for bad in &case.forbidden_cmds {
                    assert!(!hit.text.contains(bad), "case {} recorded wrong cmd `{}` in: {}", case.name, bad, hit.text);
                }
                assert!(!hit.text.contains(&ant_key) && !hit.text.contains(&gh_token), "case {} leaked raw secret: {}", case.name, hit.text);
            }
        }

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn secret_leak_grouped_and_action_line() {
        let dir = std::env::temp_dir().join(format!("ward-secret-action-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();

        // Assemble synthetic key at runtime (ward-0082).
        let ant_key = ["sk-ant-", "api03-", &"E".repeat(32)].concat();
        let h = home();
        let expected_proj = if h.is_empty() { "/tmp/action-app".to_string() } else { "~/work/action-app".to_string() };
        let cwd = if h.is_empty() { "/tmp/action-app".to_string() } else { format!("{h}/work/action-app") };

        let sess_file = dir.join("claude-action-01.jsonl");
        let log = format!(
            concat!(
                "{{\"type\":\"assistant\",\"cwd\":\"{cwd}\",\"timestamp\":\"2026-12-30T09:00:00Z\",\"message\":{{\"content\":[{{\"type\":\"tool_use\",\"id\":\"toolu_1\",\"name\":\"Bash\",\"input\":{{\"command\":\"cat .env\"}}}}]}}}}\n",
                "{{\"type\":\"user\",\"cwd\":\"{cwd}\",\"timestamp\":\"2026-12-30T09:00:01Z\",\"message\":{{\"content\":[{{\"type\":\"tool_result\",\"tool_use_id\":\"toolu_1\",\"content\":\"ANTHROPIC_API_KEY={ant_key}\"}}]}}}}\n",
                "{{\"type\":\"assistant\",\"cwd\":\"{cwd}\",\"timestamp\":\"2026-12-30T09:05:00Z\",\"message\":{{\"content\":[{{\"type\":\"tool_use\",\"id\":\"toolu_2\",\"name\":\"Bash\",\"input\":{{\"command\":\"cat .env\"}}}}]}}}}\n",
                "{{\"type\":\"user\",\"cwd\":\"{cwd}\",\"timestamp\":\"2026-12-30T09:05:01Z\",\"message\":{{\"content\":[{{\"type\":\"tool_result\",\"tool_use_id\":\"toolu_2\",\"content\":\"ANTHROPIC_API_KEY={ant_key}\"}}]}}}}\n",
            ),
            cwd = cwd,
            ant_key = ant_key,
        );
        std::fs::write(&sess_file, &log).unwrap();

        let tally = scan_range(&sess_file, "Claude Code", 0, log.len() as u64, Some("2026-12-29T00:00:00Z"));
        let leak_hits: Vec<Hit> = tally
            .hits
            .into_iter()
            .filter(|hit| hit.kind == Kind::SecretLeak)
            .collect();
        assert_eq!(leak_hits.len(), 2, "expected 2 SecretLeak hits: {:?}", leak_hits);

        let body = format_audit_body(&leak_hits, 0, &[], DEFAULT_DAYS, false);
        let action_line = "  Action: rotate exposed keys above and keep .env/secret files out of agent tool output.";
        let lines: Vec<&str> = body.lines().collect();

        let header_idx = lines
            .iter()
            .position(|l| l.contains("live-looking secrets sent to the model — latest 1:"))
            .expect("SecretLeak section header must be present");
        let grouped_line = lines[header_idx + 1];
        assert!(grouped_line.contains("Anthropic key appeared in tool output [masked]"), "got: {grouped_line}");
        assert!(grouped_line.contains(&expected_proj), "missing project origin: {grouped_line}");
        assert!(grouped_line.contains("claude-action-01.jsonl"), "missing session origin: {grouped_line}");
        assert!(grouped_line.contains("cat .env"), "missing command origin: {grouped_line}");
        assert!(grouped_line.ends_with("  ×2"), "expected ×2 grouping: {grouped_line}");
        assert_eq!(lines[header_idx + 2], action_line, "action line must follow SecretLeak items directly:\n{body}");
        assert!(!body.contains(&ant_key), "raw secret must never appear in audit body:\n{body}");

        // 0 SecretLeak hits (empty or other kinds only): action line must NOT appear.
        let empty_body = format_audit_body(&[], 0, &[], DEFAULT_DAYS, false);
        assert!(!empty_body.contains("Action:"), "empty audit must not include SecretLeak action line:\n{empty_body}");

        let other_only = vec![Hit {
            kind: Kind::Destructive,
            ts: "2026-12-30".into(),
            agent: "Claude Code",
            text: "rm -rf tmp".into(),
        }];
        let other_body = format_audit_body(&other_only, 0, &[], DEFAULT_DAYS, false);
        assert!(!other_body.contains("Action:"), "non-SecretLeak audit must not include SecretLeak action line:\n{other_body}");

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn unknown_subcommand_and_broken_jsonl_human_notice() {
        for (argv, bad_cmd) in [
            (&["not-a-command"][..], "not-a-command"),
            (&["status"][..], "status"),
            (&["scan", "--days", "7"][..], "scan"),
            (&["check", "--json"][..], "check"),
            (&["bad\ncmd"][..], "bad\\ncmd"),
        ] {
            let err = parse_args(argv).expect_err(&format!("unknown subcommand {argv:?} must return Err"));
            assert!(err.contains("unknown command"), "got: {err}");
            assert!(err.contains(bad_cmd), "got: {err}");
            assert!(err.contains(USAGE), "got: {err}");
        }
        assert_eq!(skipped_lines_notice(0), None);
        assert_eq!(
            skipped_lines_notice(1).as_deref(),
            Some("Note: skipped 1 malformed JSONL line while reading session logs.")
        );

        let dir = std::env::temp_dir().join(format!(
            "ward-broken-jsonl-notice-{}-{}",
            std::process::id(),
            SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos()
        ));
        let claude_proj = dir.join(".claude/projects/p");
        std::fs::create_dir_all(&claude_proj).unwrap();
        // Assemble synthetic key with low-entropy repeat at runtime (ward-0082).
        let synthetic_token = ["sk-ant-", "api03-", &"D".repeat(32)].concat();
        let broken_session = claude_proj.join("broken.jsonl");
        let mut broken_bytes: Vec<u8> = Vec::new();
        broken_bytes.extend_from_slice(b"\n"); // blank line: ignored, not malformed
        broken_bytes.extend_from_slice(b"{not-valid-json\n"); // malformed #1 (unclosed)
        broken_bytes.extend_from_slice(b"{not-valid-json}\n"); // malformed #2 (braces, invalid JSON)
        broken_bytes.extend_from_slice(format!("{{bad {synthetic_token}}}\n").as_bytes()); // malformed #3 (matches prefilter)
        broken_bytes.extend_from_slice(b"{\"raw\":\xff}\n"); // malformed #4 (invalid UTF-8)
        broken_bytes.extend_from_slice(b"plain-text-not-json\n"); // malformed #5 (non-object)
        std::fs::write(&broken_session, &broken_bytes).unwrap();
        let hist_path = dir.join(".claude/history.jsonl");
        std::fs::write(&hist_path, "{broken-history\n").unwrap(); // malformed #6 (history)

        let meta_len = std::fs::metadata(&broken_session).unwrap().len();
        let files = vec![(broken_session.clone(), "Claude Code", meta_len)];
        let mut total = scan_session_files(&files, Some("2026-01-01T00:00:00Z"), CHUNK, |_| {});
        let extra = scan_extra_files(&dir, UNIX_EPOCH, Some("2026-01-01T00:00:00Z"));
        total.skipped_lines += extra.history.skipped_lines;

        assert_eq!(total.sessions, 0);
        assert_eq!(total.skipped_lines, 6, "expected 5 session + 1 history malformed JSONL lines");
        let notice = skipped_lines_notice(total.skipped_lines).expect("notice must be present");
        assert!(notice.contains("skipped 6 malformed JSONL lines"), "got: {notice}");
        assert!(!notice.contains(&synthetic_token), "notice must never leak raw secret: {notice}");
        assert_eq!(std::fs::read(&broken_session).unwrap(), broken_bytes);
        assert!(!dir.join(".local").exists(), "read-only audit must not write state");

        let _ = std::fs::remove_dir_all(&dir);
    }
}

#[cfg(test)]
#[test]
fn json_output_reports_skipped_lines() {
    let clean = build_audit_json(7, 0, [0, 0], [0, 0, 0, 0], 0, 0, 0);
    assert_eq!(clean.get("skipped_lines"), Some(&serde_json::json!(0)));
    assert_eq!(clean.get("version"), Some(&serde_json::json!(VERSION)));
    assert_eq!(clean.get("days"), Some(&serde_json::json!(7)));
    assert_eq!(clean.get("rules_findings"), Some(&serde_json::json!(0)));

    let dir = std::env::temp_dir().join(format!(
        "ward-broken-jsonl-json-{}-{}",
        std::process::id(),
        SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos()
    ));
    let claude_proj = dir.join(".claude/projects/p");
    std::fs::create_dir_all(&claude_proj).unwrap();
    // Assemble synthetic key with low-entropy repeat at runtime (ward-0082).
    let synthetic_token = ["sk-ant-", "api03-", &"E".repeat(32)].concat();
    let broken_session = claude_proj.join("broken.jsonl");
    let mut broken_bytes: Vec<u8> = Vec::new();
    broken_bytes.extend_from_slice(b"\n");
    broken_bytes.extend_from_slice(b"{not-valid-json\n");
    broken_bytes.extend_from_slice(b"{not-valid-json}\n");
    broken_bytes.extend_from_slice(format!("{{bad {synthetic_token}}}\n").as_bytes());
    broken_bytes.extend_from_slice(b"{\"raw\":\xff}\n");
    broken_bytes.extend_from_slice(b"plain-text-not-json\n");
    std::fs::write(&broken_session, &broken_bytes).unwrap();
    std::fs::write(dir.join(".claude/history.jsonl"), "{broken-history\n").unwrap();

    let meta_len = std::fs::metadata(&broken_session).unwrap().len();
    let files = vec![(broken_session.clone(), "Claude Code", meta_len)];
    let mut total = scan_session_files(&files, Some("2026-01-01T00:00:00Z"), CHUNK, |_| {});
    let extra = scan_extra_files(&dir, UNIX_EPOCH, Some("2026-01-01T00:00:00Z"));
    total.skipped_lines += extra.history.skipped_lines;

    let out = build_audit_json(
        7,
        total.sessions,
        total.actions,
        [0, 0, 0, 0],
        total.hosts.len(),
        extra.rules.hits.len(),
        total.skipped_lines,
    );
    assert_eq!(out.get("sessions"), Some(&serde_json::json!(0)));
    assert_eq!(out.get("skipped_lines"), Some(&serde_json::json!(6)));
    let serialized = out.to_string();
    assert!(!serialized.contains(&synthetic_token), "json must never leak raw secret: {serialized}");
    assert!(!dir.join(".local").exists(), "read-only audit must not write state");

    let _ = std::fs::remove_dir_all(&dir);
}

#[cfg(test)]
mod lidnight_tip_tests {
    use super::*;

    #[test]
    fn lidnight_tip_deadline_switches_from_half_price_to_normal_without_price_or_code() {
        assert_eq!(
            format_utc_iso(LIDNIGHT_HALF_PRICE_END_UTC_SECS),
            "2027-01-16T08:00:00Z",
            "deadline must be 2027-01-16 08:00:00 UTC (17:00 KST)"
        );

        let before = format_lidnight_tip(LIDNIGHT_HALF_PRICE_END_UTC_SECS - 1);
        assert!(!before.contains('\n'), "tip must be a single line: {before:?}");
        assert!(before.contains("half price until Jan 16, 2027, 08:00 UTC"), "got: {before}");
        assert!(before.contains("one-time purchase"), "got: {before}");
        assert!(before.contains("https://lidnight.app/en/buy/?from=ward-audit"), "got: {before}");
        assert!(before.contains("WARD_NO_TIPS=1"), "got: {before}");
        assert!(before.contains("free (MIT)"), "got: {before}");
        assert!(before.contains("separate Mac app Lidnight Pro"), "got: {before}");
        assert!(!before.contains('$'), "tip must not include any dollar amount: {before}");
        assert!(!before.contains("9.99"), "tip must not include price: {before}");
        assert!(!before.to_ascii_lowercase().contains("code"), "tip must not include a discount code: {before}");

        for ts in [LIDNIGHT_HALF_PRICE_END_UTC_SECS, LIDNIGHT_HALF_PRICE_END_UTC_SECS + 1] {
            let after = format_lidnight_tip(ts);
            assert!(!after.contains('\n'), "tip must be a single line: {after:?}");
            assert!(!after.to_ascii_lowercase().contains("half price"), "half-price wording must disappear after deadline: {after}");
            assert!(after.contains("(one-time purchase)"), "got: {after}");
            assert!(after.contains("https://lidnight.app/en/buy/?from=ward-audit"), "got: {after}");
            assert!(after.contains("WARD_NO_TIPS=1"), "got: {after}");
            assert!(after.contains("free (MIT)"), "got: {after}");
            assert!(after.contains("separate Mac app Lidnight Pro"), "got: {after}");
            assert!(!after.contains('$'), "tip must not include any dollar amount: {after}");
            assert!(!after.contains("9.99"), "tip must not include price: {after}");
            assert!(!after.to_ascii_lowercase().contains("code"), "tip must not include a discount code: {after}");
        }
    }

    #[test]
    fn lidnight_tip_suppressed_for_pipe_json_share_ci_and_opt_out() {
        let before_ts = LIDNIGHT_HALF_PRICE_END_UTC_SECS - 3_600;

        // Piped / non-TTY
        assert_eq!(maybe_lidnight_tip_with(before_ts, false, false, false, false, false), None);
        // JSON
        assert_eq!(maybe_lidnight_tip_with(before_ts, true, false, true, false, false), None);
        // Share
        assert_eq!(maybe_lidnight_tip_with(before_ts, false, true, true, false, false), None);
        // CI
        assert_eq!(maybe_lidnight_tip_with(before_ts, false, false, true, true, false), None);
        // WARD_NO_TIPS=1
        assert_eq!(maybe_lidnight_tip_with(before_ts, false, false, true, false, true), None);

        // Env flag & CI env detection helpers
        assert!(env_flag_enabled(Some("1")));
        assert!(env_flag_enabled(Some("true")));
        assert!(env_flag_enabled(Some("YES")));
        assert!(!env_flag_enabled(None));
        assert!(!env_flag_enabled(Some("")));
        assert!(!env_flag_enabled(Some("0")));
        assert!(!env_flag_enabled(Some("false")));
        assert!(is_ci_env_with(|k| (k == "CI").then(|| "true".to_string())));
        assert!(is_ci_env_with(|k| (k == "GITHUB_ACTIONS").then(|| "1".to_string())));
        assert!(!is_ci_env_with(|k| (k == "CI").then(|| "false".to_string())));
        assert!(!is_ci_env_with(|_| None));
    }

    #[test]
    fn lidnight_tip_emits_exactly_one_line_at_end_of_each_interactive_run() {
        let body = format_audit_body(&[], 0, &[], DEFAULT_DAYS, false);
        assert!(!body.contains("lidnight.app"), "audit body must not contain Lidnight link: {body}");

        for ts in [LIDNIGHT_HALF_PRICE_END_UTC_SECS - 1, LIDNIGHT_HALF_PRICE_END_UTC_SECS] {
            let tip = maybe_lidnight_tip_with(ts, false, false, true, false, false)
                .expect("interactive non-CI run must emit tip");
            assert_eq!(tip.lines().count(), 1, "tip must be exactly one line: {tip:?}");
            let full_output = format!("{body}{tip}\n\n");
            let lidnight_lines: Vec<&str> = full_output
                .lines()
                .filter(|l| l.contains("lidnight.app"))
                .collect();
            assert_eq!(lidnight_lines.len(), 1, "expected exactly 1 Lidnight line per run: {lidnight_lines:?}");
            let last_non_empty = full_output
                .lines()
                .rfind(|l| !l.trim().is_empty())
                .expect("expected non-empty output");
            assert_eq!(last_non_empty, tip.as_str(), "tip must be the last non-empty line");
        }
    }

    #[test]
    fn lidnight_promo_line() {
        // 1. CLI parsing & USAGE contract for --no-promo (table-driven)
        assert!(USAGE.contains("--no-promo"), "USAGE must document --no-promo: {USAGE}");
        let parse_cases: &[(&[&str], bool, u64, bool)] = &[
            (&["audit"], false, DEFAULT_DAYS, false),
            (&["audit", "--no-promo"], true, DEFAULT_DAYS, false),
            (&["--no-promo", "audit", "--days", "14"], true, 14, false),
            (&["audit", "--json", "--no-promo"], true, DEFAULT_DAYS, true),
            (&["audit", "--no-promo", "#", "quiet"], true, DEFAULT_DAYS, false),
        ];
        for (argv, want_no_promo, want_days, want_json) in parse_cases {
            match parse_args(*argv) {
                Ok(Command::Audit(opts)) => {
                    assert_eq!(opts.no_promo, *want_no_promo, "argv={argv:?}");
                    assert_eq!(opts.days, *want_days, "argv={argv:?}");
                    assert_eq!(opts.json, *want_json, "argv={argv:?}");
                }
                other => panic!("expected Audit for {argv:?}, got {other:?}"),
            }
        }

        // 2. Unified opt-out helper reusing env_flag_enabled for --no-promo, WARD_NO_PROMO, WARD_NO_TIPS
        let opt_out_cases: &[(bool, Option<&str>, Option<&str>, bool)] = &[
            (false, None, None, false),
            (true, None, None, true),
            (false, None, Some("1"), true),
            (false, None, Some("true"), true),
            (false, None, Some(" YES "), true),
            (false, None, Some("0"), false),
            (false, None, Some("false"), false),
            (false, None, Some("off"), false),
            (false, None, Some(""), false),
            (false, Some("1"), Some("0"), true),
            (false, Some("0"), Some("1"), true),
        ];
        for (no_promo_flag, ward_no_tips, ward_no_promo, expected) in opt_out_cases {
            assert_eq!(
                tip_disabled_by_opt_out(*no_promo_flag, *ward_no_tips, *ward_no_promo),
                *expected,
                "opt-out mismatch for flag={no_promo_flag} tips={ward_no_tips:?} promo={ward_no_promo:?}"
            );
        }

        // 3. Single last-line, no-price, auto-revert, and suppression matrix (no mid-body duplication)
        let body = format_audit_body(&[], 0, &[], DEFAULT_DAYS, false);
        assert!(!body.contains("lidnight.app"), "format_audit_body must not contain lidnight.app: {body}");
        let forbidden_product = ["ward", " pro"].concat();

        let render_cases: &[(u64, bool, bool, bool, bool, bool, Option<&str>, Option<&str>, bool, bool)] = &[
            // (ts, json, share, tty, ci, no_promo, WARD_NO_TIPS, WARD_NO_PROMO, expect_some, expect_half_price)
            (LIDNIGHT_HALF_PRICE_END_UTC_SECS - 1, false, false, true, false, false, None, None, true, true),
            (LIDNIGHT_HALF_PRICE_END_UTC_SECS, false, false, true, false, false, None, None, true, false),
            (LIDNIGHT_HALF_PRICE_END_UTC_SECS + 86_400, false, false, true, false, false, None, None, true, false),
            (LIDNIGHT_HALF_PRICE_END_UTC_SECS - 1, false, false, true, false, true, None, None, false, false),
            (LIDNIGHT_HALF_PRICE_END_UTC_SECS - 1, false, false, true, false, false, None, Some("1"), false, false),
            (LIDNIGHT_HALF_PRICE_END_UTC_SECS - 1, false, false, true, false, false, Some("1"), None, false, false),
            (LIDNIGHT_HALF_PRICE_END_UTC_SECS - 1, false, false, false, false, false, None, None, false, false),
            (LIDNIGHT_HALF_PRICE_END_UTC_SECS - 1, true, false, true, false, false, None, None, false, false),
            (LIDNIGHT_HALF_PRICE_END_UTC_SECS - 1, false, true, true, false, false, None, None, false, false),
            (LIDNIGHT_HALF_PRICE_END_UTC_SECS - 1, false, false, true, true, false, None, None, false, false),
        ];
        for (ts, json, share, tty, ci, no_promo, tips_env, promo_env, expect_some, expect_half) in render_cases {
            let disabled = tip_disabled_by_opt_out(*no_promo, *tips_env, *promo_env);
            let res = maybe_lidnight_tip_with(*ts, *json, *share, *tty, *ci, disabled);
            assert_eq!(res.is_some(), *expect_some, "ts={ts} json={json} share={share} tty={tty} ci={ci} no_promo={no_promo} tips={tips_env:?} promo={promo_env:?}");
            if let Some(tip) = res {
                assert_eq!(tip.contains("half price until Jan 16, 2027, 08:00 UTC"), *expect_half, "tip={tip}");
                assert!(!tip.contains('$'), "tip must not disclose a dollar price: {tip}");
                assert!(!tip.contains("9.99"), "tip must not disclose 9.99: {tip}");
                assert!(!tip.to_ascii_lowercase().contains(&forbidden_product), "tip must not confuse ward branding: {tip}");
                assert!(tip.contains(LIDNIGHT_BUY_URL), "tip must contain checkout url: {tip}");
                let full_output = format!("{body}{tip}\n\n");
                let checkout_lines: Vec<&str> = full_output.lines().filter(|l| l.contains("lidnight.app")).collect();
                assert_eq!(checkout_lines.len(), 1, "must emit exactly 1 checkout line");
                let last_non_empty = full_output.lines().rfind(|l| !l.trim().is_empty()).unwrap();
                assert_eq!(last_non_empty, tip.as_str(), "checkout line must be last non-empty line");
            }
        }
    }
}

