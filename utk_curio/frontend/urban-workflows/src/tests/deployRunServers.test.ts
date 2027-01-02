/**
 * Each stack gets the servers it may ask for runs from its environment's
 * secret, CURIO_DEPLOY_RUN_SERVERS: the whole text of the file that
 * --run-servers-file names, with a key for each server. Each job sends it to
 * the host over ssh's input, as a file of its owner's alone, and mounts it as
 * a secret beside the LLM endpoint's; Curio's command line names its path,
 * only for a release whose launcher declares the flag. The jobs' own lines run
 * here, with a stand-in for ssh.
 */
import { execFileSync } from "child_process";
import { randomBytes } from "crypto";
import * as fs from "fs";
import * as os from "os";
import * as path from "path";

import { read } from "./_support/workflowPaths";

const text = read(".github/workflows/deploy.yml");
const jobs = text.split(/^ {2}deploy-(?:dev|stable):$/m).slice(1);

const BOTH_FLAGS = 'parser.add_argument("--llm-endpoint-file")\nparser.add_argument("--run-servers-file")\n';
/** What the launcher is passed with neither file. */
const ALONE = ["--backend-url", "/api", "--exec-memory-mb", "24576"];

/** The one place of *job* that *pattern* matches. */
function only(job: string, pattern: RegExp): { at: number; lines: string } {
    const found = [...job.matchAll(pattern)];
    expect([String(pattern), found.length]).toEqual([String(pattern), 1]);
    return { at: found[0].index ?? -1, lines: found[0][0] };
}

describe.each([
    ["dev", "/srv/curio-dev", jobs[0] ?? ""],
    ["stable", "/srv/curio", jobs[1] ?? ""],
])("the servers %s may ask for runs", (_stack, checkout, job) => {
    let world: string;

    beforeEach(() => {
        world = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "curio-deploy-run-servers-")));
    });
    afterEach(() => {
        fs.rmSync(world, { recursive: true, force: true });
    });

    const inWorld = (name: string): string => path.join(world, name);
    const mode = (name: string): string => (fs.statSync(inWorld(name)).mode & 0o777).toString(8);

    function file(name: string, content: string): void {
        fs.mkdirSync(path.dirname(inWorld(name)), { recursive: true });
        fs.writeFileSync(inWorld(name), content, { mode: 0o755 });
    }

    /** Runs the job's step that sends the file, with *secret* as the environment's: what it says, and what ssh was called with. */
    function sent(secret: string): string {
        const step = only(
            job,
            /^ {6}- name: Send the run servers\n {8}env:\n {10}CURIO_DEPLOY_RUN_SERVERS: \$\{\{ secrets\.CURIO_DEPLOY_RUN_SERVERS \}\}\n {8}run: \|\n(?: {10}[^\n]*\n)+/gm,
        );
        // The host is a folder of the test's, where what ssh is asked runs.
        const lines = step.lines.split("\n        run: |\n")[1].replace(/^ {10}/gm, "").split(checkout).join(inWorld("checkout"));
        file("bin/ssh", '#!/bin/bash\nprintf "%s\\n" "$@" >> "$WORLD/asked"\nexec bash -c "${@: -1}"\n');
        fs.mkdirSync(inWorld("checkout"), { recursive: true });
        const said = execFileSync("bash", ["--noprofile", "--norc", "-e", "-o", "pipefail", "-c", `umask 022\n${lines}`], {
            encoding: "utf-8",
            env: {
                PATH: `${inWorld("bin")}:${process.env.PATH}`, HOME: world, WORLD: world, CURIO_DEPLOY_RUN_SERVERS: secret,
            },
        });
        return said + fs.readFileSync(inWorld("asked"), "utf-8");
    }

    /** The launcher's arguments and the secrets' lines that the job writes into the site file of a checkout that holds *files*. */
    function site(files: Record<string, string>): { args: string[]; secrets: string[] } {
        for (const [name, content] of Object.entries(files)) file(`checkout/${name}`, content);
        const command = only(job, /^ +printf ' {4}command: \[[^\n]*$/gm);
        // In the job's own order, by which each is set before it is used.
        const parts = [
            command,
            only(job, /^( +)llm_args=""\n[\s\S]*?\n\1fi$/gm),
            only(job, /^( +)servers_args=""\n[\s\S]*?\n\1fi$/gm),
            only(job, /^( +)curio_secrets=""\n[\s\S]*?\n\1if \[ -n "\$curio_secrets" \]; then\n[^\n]*\n\1fi$/gm),
            only(job, /^( +)if \[ -n "\$secret_files" \]; then\n[^\n]*\n\1fi$/gm),
        ].sort((one, other) => one.at - other.at);
        const others = [...command.lines.matchAll(/"\$([a-z]+_args)"/g)]
            .map((match) => match[1])
            .filter((name) => name !== "llm_args" && name !== "servers_args");
        const script = ["set -euo pipefail", "site=site.yml", ...others.map((name) => `${name}=""`), ...parts.map((part) => part.lines)];
        execFileSync("bash", ["-c", script.join("\n")], { cwd: inWorld("checkout") });
        const [first, ...secrets] = fs.readFileSync(inWorld("checkout/site.yml"), "utf-8").trimEnd().split("\n");
        return { args: JSON.parse(first.replace("    command: ", "")), secrets };
    }

    test("reach the host over ssh's input alone, as a file only its owner reads", () => {
        const key = randomBytes(32).toString("hex");
        const servers = `[runs.example.org]\nport=8443\nkey=${key}\ncertificate=bWFkZSB1cA==\n\n[other.example.org]\nkey=${key}\ncertificate=bWFkZSB1cA==`;
        const told = sent(servers);
        expect(fs.readdirSync(inWorld("checkout/.secrets"))).toEqual(["run-servers"]);
        expect(fs.readFileSync(inWorld("checkout/.secrets/run-servers"), "utf-8")).toBe(`${servers}\n`);
        expect([mode("checkout/.secrets"), mode("checkout/.secrets/run-servers")]).toEqual(["700", "600"]);
        expect(told).toContain("Sent the run servers");
        expect(told).not.toContain(key);
        expect(told).not.toContain("example.org");
    });

    test("go from the host once the environment has no such secret", () => {
        sent("[runs.example.org]");
        expect(sent("")).toContain("the stack asks no server for runs");
        expect(fs.readdirSync(inWorld("checkout/.secrets"))).toEqual([]);
    });

    test("are a secret of the stack beside the LLM endpoint's, each key once in its site file", () => {
        const flags = { "utk_curio/main.py": BOTH_FLAGS };
        const endpoint = { ".secrets/llm-endpoint": "sent\n" };
        const servers = { ".secrets/run-servers": "sent\n" };
        const endpointArgs = ["--llm-endpoint-file", "/run/secrets/curio_llm_endpoint"];
        const serversArgs = ["--run-servers-file", "/run/secrets/curio_run_servers"];
        const endpointFile = `curio_llm_endpoint: {file: ${inWorld("checkout/.secrets/llm-endpoint")}}`;
        const serversFile = `curio_run_servers: {file: ${inWorld("checkout/.secrets/run-servers")}}`;

        const answers = [flags, { ...flags, ...endpoint }, { ...flags, ...servers }, { ...flags, ...endpoint, ...servers }].map((files) => {
            fs.rmSync(inWorld("checkout"), { recursive: true, force: true });
            return site(files);
        });
        expect(answers).toEqual([
            { args: ALONE, secrets: [] },
            { args: [...ALONE, ...endpointArgs], secrets: ["    secrets: [curio_llm_endpoint]", `secrets: {${endpointFile}}`] },
            { args: [...ALONE, ...serversArgs], secrets: ["    secrets: [curio_run_servers]", `secrets: {${serversFile}}`] },
            {
                args: [...ALONE, ...endpointArgs, ...serversArgs],
                secrets: ["    secrets: [curio_llm_endpoint, curio_run_servers]", `secrets: {${endpointFile}, ${serversFile}}`],
            },
        ]);
    });

    test("are named to no release whose launcher does not declare the flag", () => {
        expect(read("utk_curio/main.py")).toMatch(/add_argument\(\s*"--run-servers-file"/);
        const older = { "utk_curio/main.py": BOTH_FLAGS.split("\n")[0], ".secrets/run-servers": "sent\n" };
        expect(site(older)).toEqual({ args: ALONE, secrets: [] });
    });
});

test("there are two stacks", () => {
    expect(jobs).toHaveLength(2);
});
