#!/usr/bin/env node
import { chmodSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs"
import { homedir } from "node:os"
import { dirname, join } from "node:path"
import { hashPassword } from "../lib/auth-store.js"

const dshHome = process.env.DSH_HOME || "/data/tianqi-1209-写作/dsh-home"
const usersPath = join(dshHome, "feasi-auth-users.json")

function load() {
  if (!existsSync(usersPath)) return { version: 1, users: {} }
  return JSON.parse(readFileSync(usersPath, "utf8"))
}
function save(doc) {
  mkdirSync(dirname(usersPath), { recursive: true })
  writeFileSync(usersPath, JSON.stringify(doc, null, 2) + "\n", { mode: 0o600 })
  try { chmodSync(usersPath, 0o600) } catch {}
}

const [cmd, username, password, displayName] = process.argv.slice(2)
if (cmd === "list") {
  const doc = load()
  console.log(Object.keys(doc.users).map((u) => `- ${u} (enabled=${doc.users[u].enabled !== false})`).join("\n") || "(empty)")
} else if (cmd === "set" && username && password) {
  const doc = load()
  doc.users[username] = {
    username,
    displayName: displayName || username,
    passwordHash: hashPassword(password),
    enabled: true,
    updatedAt: new Date().toISOString()
  }
  save(doc)
  console.log(`Updated user: ${username} in ${usersPath}`)
} else if (cmd === "delete" && username) {
  const doc = load()
  delete doc.users[username]
  save(doc)
  console.log(`Deleted user: ${username}`)
} else {
  console.log("Usage:\n  node manage-users.mjs list\n  node manage-users.mjs set <username> <password> [displayName]\n  node manage-users.mjs delete <username>")
  process.exit(1)
}
