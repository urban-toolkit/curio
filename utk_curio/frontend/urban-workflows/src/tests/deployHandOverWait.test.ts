/**
 * The sandbox serves only once its start has handed each account's folders
 * to the account's own system account, a pass that can take long the first
 * time on a large server. While it runs it writes how far it has come in
 * exec-scratch (account_folders.py's PROGRESS), and every line it says goes
 * to a log there that no start empties (LOG). Each deploy job's wait for the
 * stack to serve reads that line through `docker compose exec`: it waits on
 * while the line changes, up to a cap, prints it every minute, and prints the
 * log when it gives up. The files are read as text, as
 * deployMediaCacheFile.test.ts reads deploy.yml.
 */
import { read } from "./_support/workflowPaths";

const text = read(".github/workflows/deploy.yml");
const jobs = text.split(/^ {2}deploy-(?:dev|stable):$/m).slice(1);
/** Each stack's Compose project and its job's text. */
const STACKS: Array<[string, string]> = [
    ["curio-dev", jobs[0] ?? ""],
    ["curio", jobs[1] ?? ""],
];

/** A string constant of the sandbox's account_folders.py. */
function constant(name: string): string {
    const match = new RegExp(`^${name} = "([^"]+)"$`, "m").exec(read("utk_curio/sandbox/isolation/account_folders.py"));
    expect(match).not.toBeNull();
    return match?.[1] ?? "";
}

/**
 * exec-scratch, as the stack's launcher places it: beside the shared data
 * folder, ./.curio/data from the image's working folder by default.
 */
function scratch(): string {
    expect(read("utk_curio/cli/environment.py")).toContain('str(Path("./.curio/data").resolve())');
    expect(read("utk_curio/sandbox/isolation/exec_folders.py")).toMatch(/^SCRATCH_SUBDIR = "exec-scratch"$/m);
    return ".curio/exec-scratch";
}

/** A job's wait for health: from its echo to the `done` that ends its loop. */
function healthWait(job: string): string {
    const start = job.indexOf('echo "=== waiting for health ==="');
    expect(start).toBeGreaterThan(-1);
    expect(job.indexOf('echo "=== waiting for health ==="', start + 1)).toBe(-1);
    const end = job.indexOf("\n          done\n", start);
    expect(end).toBeGreaterThan(start);
    return job.slice(start, end);
}

describe("Each deploy job's wait for the stack to serve", () => {
    test("there is one for each stack", () => {
        expect(jobs).toHaveLength(2);
    });

    test.each(STACKS)("%s reads, through Docker, how far the start's hand-over has come", (project, job) => {
        const wait = healthWait(job);
        expect(wait).toContain(`\n          progress_file=${scratch()}/${constant("PROGRESS")}\n`);
        expect(wait).toContain(
            `now="$(docker compose -p ${project} exec -T curio cat "$progress_file" 2>/dev/null < /dev/null || true)"`,
        );
    });

    test.each(STACKS)("%s waits on while that line changes, 420 s past its last change and 3 hours at most", (_project, job) => {
        const wait = healthWait(job);
        expect(wait).toContain("\n          deadline=$((SECONDS + 420))\n          cap=$((SECONDS + 10800))\n");
        expect(wait).toMatch(
            /\n( +)if \[ -n "\$now" \] && \[ "\$now" != "\$progress" \]; then\n\1 {2}progress="\$now"\n\1 {2}deadline=\$\(\(SECONDS \+ 420\)\)\n\1fi\n/,
        );
        expect(wait).toContain('if [ "$SECONDS" -ge "$deadline" ] || [ "$SECONDS" -ge "$cap" ]; then');
        expect(wait).toMatch(/\n +sleep 5$/);
    });

    test.each(STACKS)("%s prints that line every minute", (_project, job) => {
        expect(healthWait(job)).toMatch(
            /\n( +)if \[ -n "\$now" \] && \[ \$\(\(SECONDS - printed\)\) -ge 60 \]; then\n\1 {2}echo "\$now"\n\1 {2}printed=\$SECONDS\n\1fi\n/,
        );
    });

    test.each(STACKS)("%s prints the hand-over's log when it gives up", (_project, job) => {
        const wait = healthWait(job);
        const givesUp = wait.indexOf('if [ "$SECONDS" -ge "$deadline" ] || [ "$SECONDS" -ge "$cap" ]; then');
        const log = wait.indexOf(
            `docker run --rm --pull=never -v "$PWD:/w" -w /w "$curio_image" tail -n 100 ${scratch()}/${constant("LOG")} < /dev/null || true`,
        );
        expect(givesUp).toBeGreaterThan(-1);
        expect(log).toBeGreaterThan(givesUp);
        expect(wait.indexOf("exit 1", log)).toBeGreaterThan(log);
        expect(wait.slice(givesUp, log)).toContain('echo "::error::the stack never became healthy');
    });
});
