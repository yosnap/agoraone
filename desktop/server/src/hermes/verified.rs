//! Whether the installed Hermes is the commit AgoraOne was verified against (read only: `git rev-parse` and
//! `git status`), so the interface can warn before the user writes anything.

use serde_json::{Value, json};
use tokio::process::Command;

use super::location::HermesLocation;

/// The commit the bridges accept. Keep it equal to `EXPECTED_COMMIT` in `python/hermes_*.py`.
pub const EXPECTED_COMMIT: &str = "d1b46d718ffe675427928eff7e5fff69bcb4519b";

async fn git(location: &HermesLocation, args: &[&str]) -> Option<String> {
    // macOS and Linux keep the fixed system git, as the bridges do; Windows has no fixed path.
    let program = if cfg!(windows) { "git" } else { "/usr/bin/git" };
    let mut command = Command::new(program);
    command.arg("-C").arg(&location.installation).args(args).env_clear().kill_on_drop(true);
    crate::platform::apply_minimal_os_env(&mut command);
    let output = tokio::time::timeout(std::time::Duration::from_secs(5), command.output()).await.ok()?.ok()?;
    output.status.success().then(|| String::from_utf8_lossy(&output.stdout).trim().to_string())
}

/// `{ verified, expected, installed, dirty }` with 7-character commits; `verified` is null when git cannot say.
pub async fn commit_check(location: &HermesLocation) -> Value {
    let expected = &EXPECTED_COMMIT[..7];
    let (Some(revision), Some(changes)) = (git(location, &["rev-parse", "HEAD"]).await, git(location, &["status", "--porcelain", "--untracked-files=no"]).await) else {
        return json!({ "verified": null, "expected": expected });
    };
    let dirty = !changes.is_empty();
    let installed: String = revision.chars().take(7).collect();
    json!({ "verified": revision == EXPECTED_COMMIT && !dirty, "expected": expected, "installed": installed, "dirty": dirty })
}

#[cfg(test)]
mod tests {
    #[test]
    fn expected_commit_matches_the_bridges() {
        for bridge in ["hermes_bridge.py", "hermes_agent_bridge.py", "hermes_manage.py", "hermes_mcp_call.py"] {
            let source = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/python/").to_string() + bridge).unwrap();
            assert!(source.contains(&format!("EXPECTED_COMMIT = \"{}\"", super::EXPECTED_COMMIT)), "{bridge}");
        }
    }
}
