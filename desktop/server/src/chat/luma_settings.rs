//! Luma's settings: the name the user gives her and a short text about her role and tone. They live in
//! `luma.json` in AgoraOne's data folder; the server composes them into Luma's identity each turn, as data
//! that never enables tools. Before a change the previous value is copied to `luma-backups`.

use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use axum::Json;
use axum::body::Bytes;
use axum::extract::State;
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use serde::{Deserialize, Serialize};

use crate::AppState;
use crate::js::now_iso;
use crate::platform::{create_dir_mode, create_mode_file};
use crate::security::error;

pub const DEFAULT_NAME: &str = "Luma";
pub const MAX_NAME: usize = 40;
pub const MAX_ABOUT: usize = 2000;
const MAX_BODY: usize = 8 * 1024;
const KEEP_BACKUPS: usize = 20;

#[derive(Serialize, Deserialize, Clone, Debug, PartialEq)]
pub struct LumaSettings {
    pub name: String,
    pub about: String,
}

impl Default for LumaSettings {
    fn default() -> Self {
        Self { name: DEFAULT_NAME.into(), about: String::new() }
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Body {
    name: String,
    about: String,
}

fn file(data: &Path) -> PathBuf {
    data.join("luma.json")
}

/// The saved settings; a missing, corrupt or invalid file is the default.
pub fn load(data: &Path) -> LumaSettings {
    let saved = fs::read(file(data)).ok().and_then(|bytes| serde_json::from_slice::<Body>(&bytes).ok());
    saved.and_then(|b| validate(&b.name, &b.about).ok()).unwrap_or_default()
}

/// Trims and checks both texts. An empty name is "Luma"; an empty text adds nothing.
pub fn validate(name: &str, about: &str) -> Result<LumaSettings, &'static str> {
    let name = name.replace("\r\n", "\n");
    let name = name.trim();
    let about = about.replace("\r\n", "\n");
    let about = about.trim();
    let bad = |c: char| c.is_control() || c == '\u{2028}' || c == '\u{2029}';
    if name.chars().count() > MAX_NAME || name.chars().any(bad) {
        return Err("El nombre admite hasta 40 caracteres, sin saltos de línea ni caracteres de control.");
    }
    if about.chars().count() > MAX_ABOUT || about.chars().any(|c| bad(c) && c != '\n') {
        return Err("«Sobre ella» admite hasta 2000 caracteres, sin caracteres de control.");
    }
    let name = if name.is_empty() { DEFAULT_NAME } else { name };
    Ok(LumaSettings { name: name.into(), about: about.into() })
}

/// Copies the current file to the backups folder before it is overwritten; keeps the last 20.
fn backup(data: &Path) -> std::io::Result<()> {
    let Ok(previous) = fs::read(file(data)) else { return Ok(()) };
    let folder = data.join("luma-backups");
    create_dir_mode(&folder, true, 0o700)?;
    let name = format!("luma.{}.bak", now_iso().replace(['-', ':'], ""));
    let mut copy = create_mode_file(&folder.join(name), false, true, 0o600)?;
    copy.write_all(&previous)?;
    copy.sync_all()?;
    let mut copies: Vec<String> = fs::read_dir(&folder)?
        .flatten()
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .filter(|f| f.starts_with("luma.") && f.ends_with(".bak"))
        .collect();
    copies.sort();
    for old in &copies[..copies.len().saturating_sub(KEEP_BACKUPS)] {
        fs::remove_file(folder.join(old))?;
    }
    Ok(())
}

fn save(data: &Path, settings: &LumaSettings) -> std::io::Result<()> {
    create_dir_mode(data, true, 0o700)?;
    backup(data)?;
    let target = file(data);
    let temp = data.join("luma.json.tmp");
    let mut out = create_mode_file(&temp, false, true, 0o600)?;
    out.write_all(&serde_json::to_vec(settings)?)?;
    out.sync_all()?;
    drop(out);
    fs::rename(&temp, &target)
}

pub async fn read(State(state): State<Arc<AppState>>) -> Response {
    Json(load(&state.config.data)).into_response()
}

pub async fn write(State(state): State<Arc<AppState>>, body: Bytes) -> Response {
    if body.len() > MAX_BODY {
        return error(StatusCode::PAYLOAD_TOO_LARGE, "La solicitud supera el tamaño permitido.");
    }
    let Ok(parsed) = serde_json::from_slice::<Body>(&body) else {
        return error(StatusCode::BAD_REQUEST, "No se pudo procesar la solicitud.");
    };
    let settings = match validate(&parsed.name, &parsed.about) {
        Ok(settings) => settings,
        Err(message) => return error(StatusCode::BAD_REQUEST, message),
    };
    let data = state.config.data.clone();
    let saved = settings.clone();
    // One save at a time: each takes a backup of the previous value and swaps the file.
    let _turn = state.luma_save.lock().await;
    match tokio::task::spawn_blocking(move || save(&data, &saved)).await {
        Ok(Ok(())) => Json(settings).into_response(),
        _ => error(StatusCode::INTERNAL_SERVER_ERROR, "No se pudieron guardar los ajustes."),
    }
}
