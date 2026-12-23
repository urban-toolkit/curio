/**
 * Both stacks give every hosted guest SAM 3 and Tile2Net, so a guest, who adds
 * no package and installs no library, runs their nodes on the host's GPU.
 * Stable deploys a release, and a launcher older than the flag refuses it and
 * does not start, so each job passes it only when its checkout's main.py
 * declares it, as it passes --model-weights-dir. A name that is no package of
 * the catalog stops the start too, so each job names Tile2Net only when its
 * checkout ships it.
 */
import { execFileSync } from "child_process";
import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { read } from "./_support/workflowPaths";

/** What *job*'s own lines pass the launcher in a checkout that holds *files*. */
function guestArgs(job: string, files: Record<string, string>): string {
    const lines = job.match(/^( +)guest_args=""\n[\s\S]*?\n\1fi$/m);
    if (!lines) throw new Error("the job sets no guest_args");
    const checkout = fs.mkdtempSync(path.join(os.tmpdir(), "guest-packages-"));
    try {
        for (const [file, text] of Object.entries(files)) {
            fs.mkdirSync(path.dirname(path.join(checkout, file)), { recursive: true });
            fs.writeFileSync(path.join(checkout, file), text);
        }
        const script = `set -euo pipefail\n${lines[0]}\nprintf %s "$guest_args"`;
        return execFileSync("bash", ["-c", script], { cwd: checkout, encoding: "utf-8" });
    } finally {
        fs.rmSync(checkout, { recursive: true, force: true });
    }
}

describe("The deploy's guest packages", () => {
    const text = read(".github/workflows/deploy.yml");

    test("each stack names SAM 3, only for a launcher that declares the flag", () => {
        expect(text.match(/grep -q -e '"--guest-packages"' utk_curio\/main\.py; then/g)).toHaveLength(2);
        expect(text.match(/guest_args=', "--guest-packages", "model\.curio\.sam3@1"'/g)).toHaveLength(2);
        expect(text.match(/guest_args=""/g)).toHaveLength(2);
    });

    test("each stack names Tile2Net beside it, only for a checkout that ships it", () => {
        const launcher = { "utk_curio/main.py": 'parser.add_argument("--guest-packages")\n' };
        const tile2net = { "packages/model.curio.tile2net@1/manifest.json": "{}" };
        const jobs = text.split(/^ {2}deploy-(?:dev|stable):$/m).slice(1);
        expect(jobs).toHaveLength(2);
        for (const job of jobs) {
            expect(guestArgs(job, { ...launcher, ...tile2net }))
                .toBe(', "--guest-packages", "model.curio.sam3@1,model.curio.tile2net@1"');
            expect(guestArgs(job, launcher)).toBe(', "--guest-packages", "model.curio.sam3@1"');
            expect(guestArgs(job, { "utk_curio/main.py": "", ...tile2net })).toBe("");
        }
    });

    test("each stack's command line carries it, with an argument for each %s", () => {
        const commands = text.match(/printf ' {4}command: \[[^\n]*/g) ?? [];
        expect(commands).toHaveLength(2);
        for (const command of commands) {
            const args = command.match(/ "\$[a-z]+_args"/g) ?? [];
            expect(args).toContain(' "$guest_args"');
            expect(command.match(/%s/g)).toHaveLength(args.length);
        }
    });

    test("each stack sets it before its command line names it", () => {
        const jobs = text.split(/^ {2}deploy-(?:dev|stable):$/m).slice(1);
        expect(jobs).toHaveLength(2);
        for (const job of jobs) {
            const command = job.search(/printf ' {4}command: \[/);
            const reset = job.indexOf('guest_args=""');
            const named = job.indexOf(`guest_args=', "--guest-packages", "model.curio.sam3@1"'`);
            expect(command).toBeGreaterThan(-1);
            expect(reset).toBeGreaterThan(-1);
            expect(named).toBeGreaterThan(reset);
            expect(named).toBeLessThan(command);
        }
    });
});
