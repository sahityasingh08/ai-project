// Google sign-in and the Google Picker. The access token stays in this page's memory: it lasts
// about an hour, is sent to our own server only with a sync, and is never stored.

const SCOPE = "https://www.googleapis.com/auth/drive.readonly";
const FOLDER = "application/vnd.google-apps.folder";
let config, signIn, ready;
let token = "", expires = 0;

const script = (src) => new Promise((done, failed) => {
  const el = document.createElement("script");
  Object.assign(el, { src, async: true, onload: done, onerror: () => failed(new Error("Can't load Google's sign-in. Check your connection and ad blocker.")) });
  document.head.append(el);
});

// Loaded before the first click, because browsers block a sign-in window that opens late
export function prepare(driveConfig) {
  config = driveConfig;
  ready = Promise.all([
    script("https://accounts.google.com/gsi/client"),
    script("https://apis.google.com/js/api.js").then(
      () => new Promise((callback, onerror) => gapi.load("picker", { callback, onerror }))),
  ]);
  ready.catch(() => {}); // reported on the first click
  return ready;
}

export const connected = () => Boolean(token) && Date.now() < expires;

export async function connect() {
  await ready;
  if (connected()) return token;
  return new Promise((done, failed) => {
    signIn = google.accounts.oauth2.initTokenClient({
      client_id: config.client_id,
      scope: SCOPE,
      callback: (reply) => {
        if (reply.error) return failed(new Error(`Google sign-in failed: ${reply.error_description || reply.error}`));
        if (!google.accounts.oauth2.hasGrantedAllScopes(reply, SCOPE)) {
          return failed(new Error("Allow access to your Drive files in the Google window to continue."));
        }
        token = reply.access_token;
        expires = Date.now() + (Number(reply.expires_in) - 60) * 1000;
        done(token);
      },
      error_callback: (error) => failed(new Error(
        error.type === "popup_failed_to_open" ? "Allow pop-ups for this page, then try again." : "Google sign-in was closed.")),
    });
    signIn.requestAccessToken({ prompt: "" });
  });
}

export function disconnect() {
  if (token) google.accounts.oauth2.revoke(token);
  token = "";
  expires = 0;
}

// Opens Google's file browser. Gives the chosen files and folders; none if it was cancelled.
export async function pick() {
  const access = await connect();
  const { ViewId, DocsView, DocsViewMode, Feature, PickerBuilder, Action } = google.picker;
  const types = [...config.mime_types, FOLDER].join(",");
  const view = (id) => new DocsView(id).setMimeTypes(types).setIncludeFolders(true).setSelectFolderEnabled(true);
  return new Promise((done) => {
    const picker = new PickerBuilder()
      .setTitle("Choose files and folders")
      .setOAuthToken(access)
      .setDeveloperKey(config.api_key)
      .setAppId(config.app_id)
      .setOrigin(location.origin)
      .enableFeature(Feature.MULTISELECT_ENABLED)
      .enableFeature(Feature.SUPPORT_DRIVES)
      .addView(view(ViewId.DOCS).setParent("root").setMode(DocsViewMode.LIST).setLabel("My Drive"))
      .addView(view(ViewId.DOCS).setEnableDrives(true).setMode(DocsViewMode.LIST).setLabel("Shared drives"))
      .addView(view(ViewId.DOCS).setOwnedByMe(false).setMode(DocsViewMode.LIST).setLabel("Shared with me"))
      .addView(new DocsView(ViewId.DOCS_IMAGES).setMode(DocsViewMode.GRID).setLabel("Images"))
      .addView(new DocsView(ViewId.DOCS_VIDEOS).setMode(DocsViewMode.GRID).setLabel("Videos"))
      .setCallback((data) => {
        if (![Action.PICKED, Action.CANCEL].includes(data.action)) return;
        picker.dispose();
        done((data.docs || []).map((d) => ({
          id: d.id, name: d.name, mime: d.mimeType, size: Number(d.sizeBytes) || 0, link: d.url || "", folder: "",
        })));
      })
      .build();
    picker.setVisible(true);
  });
}

// A small preview from Drive for an image that is not synced yet
export async function thumbnail(id) {
  if (!connected()) return "";
  const url = `https://www.googleapis.com/drive/v3/files/${encodeURIComponent(id)}?fields=thumbnailLink&supportsAllDrives=true`;
  const reply = await fetch(url, { headers: { Authorization: `Bearer ${token}` } }).catch(() => null);
  return reply?.ok ? (await reply.json()).thumbnailLink || "" : "";
}
