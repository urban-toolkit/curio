/**
 * After each deploy, Curio runs the dataflows it ships on the new stack:
 * `curio examples run` in its container, then scripts/examples_in_browser.py
 * in Chrome on the stacks' own host. Each job waits for its stack's deploy
 * job, which hands it that stack's id, names it as its docker-compose.site.yml
 * does, and fails when a dataflow does, unless a later deploy replaced the
 * stack, before the job ran or meanwhile. The files
 * are read as text, as deployBackendProcesses.test.ts reads deploy.yml, and
 * the job's step is run too, with stand-ins for Docker and Python.
 */
import { spawnSync } from "child_process";
import * as fs from "fs";
import * as os from "os";
import * as path from "path";

import { read } from "./_support/workflowPaths";

const text = read(".github/workflows/deploy.yml");

/** A top-level job's text. */
function job(name: string): string {
    const found = new RegExp(`^ {2}${name}:\\n(?: {4,}[^\\n]*\\n| *\\n)*`, "m").exec(`${text}\n`);
    if (found === null) throw new Error(`deploy.yml has no job ${name}`);
    return found[0];
}

/** The value of one of a job's own keys, or of its `env`, as written. */
function key(block: string, name: string): string {
    const found = new RegExp(`^ {4,6}${name}: (.*)$`, "m").exec(block);
    if (found === null) throw new Error(`a job has no ${name}`);
    return found[1].replace(/"/g, "");
}

describe.each([
    ["dev", "/srv/curio-dev"],
    ["stable", "/srv/curio"],
])("the deploy runs Curio's dataflows on %s", (stack, checkout) => {
    const deploy = job(`deploy-${stack}`);
    const examples = job(`examples-${stack}`);

    test("once its deploy job ended well, on the server's GPU runner and with no secret", () => {
        expect(key(examples, "needs")).toBe(`deploy-${stack}`);
        expect(key(examples, "runs-on")).toBe("[self-hosted, utk, gpu]");
        expect(key(examples, "permissions")).toBe("{}");
        expect(examples).not.toMatch(/secrets\.|^ {4}environment:/m);
    });

    test("on the stack that job started, by its container's id, its name, its ports and its checkout", () => {
        expect(key(examples, "STACK")).toBe(`\${{ needs.deploy-${stack}.outputs.stack }}`);
        expect(deploy).toContain("\n    outputs:\n      stack: ${{ steps.started.outputs.stack }}\n");
        const named = /\n {8}id: started\n {8}run: \|\n {10}stack="\$\(ssh [^\n]* "docker inspect -f '\{\{\.Id\}\}' ([a-z-]+)"\)"\n {10}echo "stack=\$stack" >> "\$GITHUB_OUTPUT"\n/.exec(deploy);
        expect(named?.[1]).toBe(key(examples, "CONTAINER"));
        // Only once the new stack passed the deploy's checks.
        expect(deploy.indexOf("id: started")).toBeGreaterThan(deploy.lastIndexOf("\n          EOF\n"));
        expect(deploy).toContain(`\n          cd ${checkout}\n`);
        expect(key(examples, "CHECKOUT")).toBe(checkout);
        const name = /^ +container_name: (?:\$\{[A-Z_]+:-)?([a-z-]+)\}?$/m.exec(deploy);
        expect(key(examples, "CONTAINER")).toBe(name?.[1]);
        const ports = /^ +ports: !override \[(.*)\]$/m.exec(deploy)?.[1] ?? "";
        const published = [...ports.matchAll(/127\.0\.0\.1:(?:\$\{[A-Z0-9_]+:-)?(\d+)\}?:(\d+)/g)]
            .map(([, host, container]) => [container, host]);
        expect(published).toEqual([
            ["5002", key(examples, "BACKEND_PORT")],
            ["8080", key(examples, "FRONTEND_PORT")],
        ]);
    });
});

describe("what each of those jobs runs", () => {
    const steps = job("examples-dev").split("\n    steps: &examples\n")[1];

    test("is one set of steps", () => {
        expect(job("examples-stable")).toContain("\n    steps: *examples\n");
        expect(steps).toBeDefined();
    });

    test("is the command, then the script, both of the release that was deployed", () => {
        expect(read("utk_curio/main.py")).toMatch(/\("examples", examples\)/);
        const server = steps.indexOf('docker exec "$STACK" python curio.py examples run');
        const chrome = steps.search(
            /docker exec "\$STACK" python curio\.py examples sign-in \\\n +\| "[^"]+" "\$CHECKOUT\/scripts\/examples_in_browser\.py" \\\n/,
        );
        expect(server).toBeGreaterThan(-1);
        expect(chrome).toBeGreaterThan(server);
        expect(steps).toContain('--page "http://localhost:$FRONTEND_PORT" --backend-port "$BACKEND_PORT" ');
        for (const flag of ["--page", "--backend-port"]) {
            expect(read("scripts/examples_in_browser.py")).toContain(`add_argument("${flag}"`);
        }
    });

    test("fails the job when a dataflow failed, unless a later deploy replaced the stack", () => {
        expect(steps).toContain("          set -euo pipefail\n");
        expect(steps.match(/\| tee -a "\$GITHUB_STEP_SUMMARY" \|\| failed=1$/gm)).toHaveLength(2);
        expect(steps).toContain(
            `replaced() { [ "$(docker inspect -f '{{.Id}}' "$CONTAINER" 2>/dev/null || true)" != "$STACK" ]; }\n`,
        );
        const before = steps.search(/\n +if replaced; then\n[^\n]*::notice::[^\n]*\n +exit 0\n +fi\n/);
        expect(before).toBeGreaterThan(-1);
        expect(before).toBeLessThan(steps.indexOf('docker exec "$STACK"'));
        expect(steps).toMatch(
            /if \[ "\$failed" = 1 \] && replaced; then\n[^\n]*::notice::[^\n]*\n +exit 0\n +fi\n +exit "\$failed"\n/,
        );
    });
});

describe("how that step ends, run with stand-ins for Docker and Python", () => {
    const step = job("examples-dev").split("\n        run: |\n")[1].split("\n").map((line) => line.slice(10)).join("\n");
    let world: string;

    beforeEach(() => {
        world = fs.mkdtempSync(path.join(os.tmpdir(), "curio-deploy-examples-"));
    });
    afterEach(() => {
        fs.rmSync(world, { recursive: true });
    });

    function file(name: string, content: string): void {
        fs.mkdirSync(path.dirname(path.join(world, name)), { recursive: true });
        fs.writeFileSync(path.join(world, name), content, { mode: 0o755 });
    }

    /** What the step ends with when the run of the dataflows does *run* to the stack, and each wait brings *pause*. */
    function ended(run: string, pause = ""): { status: number | null; waits: number; replaced: boolean } {
        file("named", "this-stack\n");
        file("running", "true\n");
        file("waits", "");
        file("run", run);
        file("pause", pause);
        file("checkout/scripts/examples_in_browser.py", "");
        file("bin/docker", `#!/bin/bash
case "$1 $3 $6" in
  "inspect {{.Id}} ") cat "$WORLD/named" ;;
  "inspect {{.State.Running}} ") cat "$WORLD/running" ;;
  "exec python run") bash "$WORLD/run" ;;
  "exec python sign-in") grep -q true "$WORLD/running" ;;
  *) echo "docker $*: not expected" >&2; exit 99 ;;
esac
`);
        file("bin/python3", `#!/bin/bash
mkdir -p "$3/bin"
printf '#!/bin/bash\\nexit 0\\n' > "$3/bin/pip"
printf '#!/bin/bash\\ncat > /dev/null\\n' > "$3/bin/python"
chmod +x "$3/bin/pip" "$3/bin/python"
`);
        file("bin/sleep", '#!/bin/bash\necho >> "$WORLD/waits"\nbash "$WORLD/pause"\n');
        const { status, stdout } = spawnSync("bash", ["--noprofile", "--norc", "-e", "-o", "pipefail", "-c", step], {
            encoding: "utf-8",
            env: {
                PATH: `${path.join(world, "bin")}:${process.env.PATH}`, WORLD: world, RUNNER_TEMP: world,
                GITHUB_STEP_SUMMARY: path.join(world, "summary"), CHECKOUT: path.join(world, "checkout"),
                STACK: "this-stack", CONTAINER: "curio-dev", BACKEND_PORT: "5012", FRONTEND_PORT: "8090",
            },
        });
        return {
            status,
            waits: fs.readFileSync(path.join(world, "waits"), "utf-8").length,
            replaced: stdout.includes("::notice::a later deploy replaced this stack while its dataflows ran"),
        };
    }

    const STOPS = 'echo false > "$WORLD/running"; exit 137\n';

    test("well when every dataflow ran", () => {
        expect(ended("exit 0\n")).toEqual({ status: 0, waits: 0, replaced: false });
    });

    test("red at once when a dataflow failed on a stack that runs", () => {
        expect(ended("exit 1\n")).toEqual({ status: 1, waits: 0, replaced: false });
    });

    test("well when a later deploy stopped the stack and its own took the name some seconds later", () => {
        const secondWait = '[ "$(wc -l < "$WORLD/waits")" -lt 2 ] || echo a-later-stack > "$WORLD/named"\n';
        expect(ended(STOPS, secondWait)).toEqual({ status: 0, waits: 2, replaced: true });
    });

    test("red when the stack stopped and none took its place, after 5 minutes", () => {
        expect(ended(STOPS)).toEqual({ status: 1, waits: 60, replaced: false });
    });

    test("red when the stack stopped by itself and Docker started it again", () => {
        expect(ended(STOPS, 'echo true > "$WORLD/running"\n')).toEqual({ status: 1, waits: 1, replaced: false });
    });
});
