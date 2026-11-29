"use strict";
/**
 * macOS only: give the packaged app an ad-hoc signature.
 *
 * Hiveswarm Desktop is not signed with an Apple Developer ID and not notarized. Without any signature a downloaded
 * copy is reported as "damaged" on Apple silicon; with an ad-hoc one it is reported as being from an unidentified
 * developer, which System Settings → Privacy & Security → Open Anyway lets through. No certificate is involved.
 * If signing fails the build carries on and the app ships as it did before.
 */
const { execFileSync } = require("node:child_process");
const path = require("node:path");

exports.default = async function afterPack(context) {
  if (context.electronPlatformName !== "darwin" || process.platform !== "darwin") return;
  const app = path.join(context.appOutDir, `${context.packager.appInfo.productFilename}.app`);
  try {
    execFileSync("codesign", ["--force", "--deep", "--sign", "-", app], { stdio: "inherit" });
    execFileSync("codesign", ["--verify", "--deep", app], { stdio: "inherit" });
    console.log(`  • ad-hoc signed  ${app}`);
  } catch (e) {
    console.warn(`  • ad-hoc signing failed (${e && e.message ? e.message : e}); the app ships unsigned`);
  }
};
