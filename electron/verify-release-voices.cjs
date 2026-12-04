const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const config = require("./package.json").build;

const workspaces = {
  darwin: "mac-arm64/Nanase VoiceLab.app/Contents/Resources/workspace",
  win32: "win-unpacked/resources/workspace",
  linux: "linux-unpacked/resources/workspace",
};
const workspace = process.argv[2] ?? path.join(__dirname, "dist", workspaces[process.platform]);
const characters = path.join(workspace, "characters");
const expected = config.extraResources.find(entry => entry.to === "workspace/characters").filter;

function filesUnder(directory) {
  return fs.readdirSync(directory, { recursive: true, withFileTypes: true })
    .filter(entry => !entry.isDirectory())
    .map(entry => path.relative(directory, path.join(entry.parentPath, entry.name))
      .split(path.sep).join("/"))
    .sort();
}

assert.deepEqual(filesUnder(characters), [...expected].sort(), "Unexpected bundled voice files");
const recordings = filesUnder(workspace).filter(file =>
  /\.(wav|wave|mp3|mp4|m4a|m4b|m4r|aac|flac|ogg|oga|opus|aif|aiff|aifc|webm|alac|wma|caf|amr|mid|midi|au|weba|audio)$/i.test(file)
);
assert.deepEqual(recordings, [], "Release bundles must contain no audio recordings");
console.log("Verified the bundled sample files and the absence of audio recordings.");
