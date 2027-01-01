use std::path::Path;
use std::process::Command;
use std::time::{SystemTime, UNIX_EPOCH};

fn count_entries_recursive(dir: &Path) -> usize {
    let Ok(rd) = std::fs::read_dir(dir) else {
        return 0;
    };
    let mut total = 0;
    for entry in rd.flatten() {
        total += 1;
        let p = entry.path();
        if p.is_dir() {
            total += count_entries_recursive(&p);
        }
    }
    total
}

#[test]
fn lidnight_tip_cli_suppressed_and_writes_zero_files_in_home_and_xdg_state() {
    let dir = std::env::temp_dir().join(format!(
        "ward-tip-cli-{}-{}",
        std::process::id(),
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    ));
    let home_dir = dir.join("home");
    let xdg_state_dir = dir.join("xdg_state");
    std::fs::create_dir_all(&home_dir).unwrap();
    std::fs::create_dir_all(&xdg_state_dir).unwrap();
    let bin = env!("CARGO_BIN_EXE_ward");

    for (label, args, extra_env) in [
        ("piped", vec!["audit"], None),
        ("json", vec!["audit", "--json"], None),
        ("share", vec!["audit", "--share"], None),
        ("opt_out", vec!["audit"], Some(("WARD_NO_TIPS", "1"))),
        ("ci", vec!["audit"], Some(("CI", "true"))),
    ] {
        let mut cmd = Command::new(bin);
        cmd.args(&args)
            .env("HOME", &home_dir)
            .env("XDG_STATE_HOME", &xdg_state_dir)
            .env_remove("CI")
            .env_remove("GITHUB_ACTIONS")
            .env_remove("GITLAB_CI")
            .env_remove("CIRCLECI")
            .env_remove("TRAVIS")
            .env_remove("BUILDKITE")
            .env_remove("JENKINS_URL")
            .env_remove("TEAMCITY_VERSION")
            .env_remove("TF_BUILD")
            .env_remove("WARD_NO_TIPS");
        if let Some((k, v)) = extra_env {
            cmd.env(k, v);
        }
        let out = cmd.output().expect("run ward binary");
        assert!(
            out.status.success(),
            "{label} failed: {}",
            String::from_utf8_lossy(&out.stderr)
        );
        let stdout = String::from_utf8_lossy(&out.stdout);
        assert!(
            !stdout.contains("lidnight.app"),
            "{label} stdout must not contain Lidnight tip when piped/json/share/ci/opt-out:\n{stdout}"
        );
        assert_eq!(
            count_entries_recursive(&home_dir),
            0,
            "{label} must create 0 new files in HOME"
        );
        assert_eq!(
            count_entries_recursive(&xdg_state_dir),
            0,
            "{label} must create 0 new files in XDG_STATE_HOME"
        );
    }

    let _ = std::fs::remove_dir_all(&dir);
}
