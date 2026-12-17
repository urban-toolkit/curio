/**
 * The bucket-mounts job pulls nothing from Docker Hub, and a PR run checks
 * reclaim's hand-back on a real self-hosted runner.
 *
 * bucket-mounts runs the deploy's rclone and SearXNG, and python:3.12-alpine,
 * as GHCR copies at their pinned digests, which copy-images makes
 * (scripts/ci_ghcr_copies.py; test_ci_ghcr_copies.py checks the copies are
 * named by the pins' digests). The CI overlays name the copies' variables in
 * place of the deploy's Docker Hub names, the job pulls each copy through
 * ci_image_slots.py, and compose and docker run pull nothing themselves.
 *
 * reclaim-hand-back runs reclaim's own step, the `&reclaim` anchor every
 * self-hosted job starts with, again after it leaves a root-owned folder and
 * an image of a CI stack's name, as a job ended before its stop-stack leaves
 * them, and then checks whose the folder is. The same lines, not a copy: the
 * step runs before checkout, so no script of the repository can hold them.
 */
import { read } from "./_support/workflowPaths";

const WORKFLOW = ".github/workflows/docker-compose.yml";
const COPIES = ["CURIO_CI_RCLONE_IMAGE", "CURIO_CI_PYTHON_IMAGE", "CURIO_CI_SEARXNG_IMAGE"];

/** One job of the workflow: its lines from `  <job>:` to the next job. */
function jobBlock(job: string): string {
    const lines = read(WORKFLOW).split("\n");
    const start = lines.findIndex((line) => line === `  ${job}:`);
    if (start < 0) throw new Error(`${WORKFLOW} has no job ${job}`);
    const end = lines.findIndex((line, i) => i > start && /^ {2}[A-Za-z0-9_-]+:\s*$/.test(line));
    return lines.slice(start, end < 0 ? undefined : end).join("\n");
}

/** A text's lines, each backslash continuation joined to the line after it, comments left out. */
function commands(text: string): string[] {
    return text
        .replace(/\\\n\s*/g, " ")
        .split("\n")
        .filter((line) => !/^\s*#/.test(line));
}

/** A job's steps, each its text from `      - ` to the next. */
function steps(job: string): string[] {
    return jobBlock(job).split(/\n(?= {6}- )/).slice(1);
}

describe("bucket-mounts takes every image it runs from GHCR", () => {
    test("its CI overlay names each image by a copy's variable, and merges after the deploy's file", () => {
        const images = read("docker/docker-compose.ci-bucket-mounts.yml")
            .split("\n")
            .filter((line) => /^ {4}image:/.test(line))
            .map((line) => line.trim());
        expect(images).toEqual([
            "image: ${CURIO_CI_RCLONE_IMAGE:?the GHCR copy of the service's rclone (scripts/ci_ghcr_copies.py env)}",
            "image: ${CURIO_CI_PYTHON_IMAGE:?the GHCR copy of python:3.12-alpine (scripts/ci_ghcr_copies.py env)}",
        ]);
        // The later file's image wins.
        expect(jobBlock("bucket-mounts")).toMatch(
            /^ {6}COMPOSE_FILE: docker\/docker-compose\.bucket-mounts\.yml:docker\/docker-compose\.ci-bucket-mounts\.yml$/m,
        );
    });

    test("it waits for copy-images, and pulls each copy through ci_image_slots.py before anything runs one", () => {
        const job = jobBlock("bucket-mounts");
        expect(job).toMatch(/^ {4}needs: \[pick-runners, copy-images\]$/m);
        expect(job).toContain("needs.copy-images.result == 'success'");
        const all = steps("bucket-mounts");
        const named = all.findIndex((step) => step.includes('python3 scripts/ci_ghcr_copies.py env | tee -a "$GITHUB_ENV"'));
        const pulled = all.findIndex((step) =>
            step.includes(`for image in ${COPIES.map((name) => `"$${name}"`).join(" ")}; do\n            python3 scripts/ci_image_slots.py pull "$image"`),
        );
        const started = all.findIndex((step) => /docker compose up\b/.test(step));
        expect(named).toBeGreaterThan(-1);
        expect(pulled).toBeGreaterThan(named);
        expect(started).toBeGreaterThan(pulled);
    });

    test("compose and docker run pull nothing in it, and no Docker Hub name is left in it", () => {
        const lines = commands(jobBlock("bucket-mounts"));
        const ups = lines.filter((line) => /\bdocker compose (?:-p \S+ )?up\b/.test(line));
        expect(ups.length).toBe(3);
        expect(ups.filter((line) => !line.includes("--pull never"))).toEqual([]);
        const runs = lines.filter((line) => /\bdocker run\b/.test(line));
        expect(runs.length).toBe(1);
        expect(runs.filter((line) => !line.includes("--pull=never") || !line.includes('"$CURIO_CI_PYTHON_IMAGE"'))).toEqual([]);
        expect(lines.filter((line) => /python:3\.12-alpine|rclone\/rclone|searxng\/searxng|docker\.io/.test(line))).toEqual([]);
    });

    test("copy-images makes the copies, with the one permission that writes them", () => {
        const job = jobBlock("copy-images");
        expect(job).toMatch(/^ {4}runs-on: ubuntu-latest$/m);
        expect(job).toMatch(/^ {4}permissions:\n {6}contents: read\n {6}packages: write$/m);
        expect(job).toContain("run: python3 scripts/ci_ghcr_copies.py copy");
    });
});

describe("a PR run checks reclaim's hand-back on a self-hosted runner", () => {
    test("reclaim-hand-back runs reclaim's own step first, and again after it leaves a root-owned folder", () => {
        const job = jobBlock("reclaim-hand-back");
        expect(job).toMatch(/^ {4}runs-on: \[self-hosted, arcade, cpu\]$/m);
        // Kept off a fork PR's run, as every self-hosted job is.
        expect(job).toContain("needs.pick-runners.result == 'success'");
        const all = steps("reclaim-hand-back").map((step) => step.trim());
        const reclaims = all.flatMap((step, i) => (step === "- *reclaim" ? [i] : []));
        expect(reclaims[0]).toBe(0);
        expect(reclaims).toHaveLength(2);
        const left = all.findIndex((step) => step.includes("mkdir -p .reclaim-check/deep && echo left > .reclaim-check/deep/file"));
        expect(left).toBeGreaterThan(0);
        expect(left).toBeLessThan(reclaims[1]);
        // As an early-ended job's: root's, with an image of a CI stack's name that reclaim looks for.
        expect(all[left]).toContain("docker tag \"$CURIO_CI_PYTHON_IMAGE\" curio-ci-reclaim-curio:check");
        expect(all[left]).toContain('test "$(stat -c %u:%g .reclaim-check/deep/file)" = 0:0');
        expect("curio-ci-reclaim-curio:").toMatch(/^(curio-ci(-[a-z-]+)?-curio):/);
        expect(read(WORKFLOW)).toContain('grep -E "^(curio-ci(-[a-z-]+)?-curio|ghcr\\.io/${GITHUB_REPOSITORY,,}-ci):"');
    });

    test("after reclaim, the folder must be the runner user's and the image gone, or the job fails", () => {
        const all = steps("reclaim-hand-back").map((step) => step.trim());
        const second = all.lastIndexOf("- *reclaim");
        const check = all[second + 1];
        expect(check).toContain('owner="$(stat -c %u:%g .reclaim-check/deep/file)"');
        expect(check).toContain('if [ "$owner" != "$(id -u):$(id -g)" ]; then');
        expect(check).toContain("if docker image inspect curio-ci-reclaim-curio:check > /dev/null 2>&1; then");
        expect(check.match(/exit 1/g)).toHaveLength(2);
    });

    test("whatever failed, its last step takes the folder and the image away, so the runner's next job finds neither", () => {
        const all = steps("reclaim-hand-back").map((step) => step.trim());
        const last = all[all.length - 1];
        expect(last).toMatch(/^- name: [^\n]*\n\s*if: always\(\)\n/);
        expect(last).toContain(
            'docker run --rm --pull=never -v "$PWD:/w" -w /w curio-ci-reclaim-curio:check rm -rf .reclaim-check || true',
        );
        expect(last).toContain("rm -rf .reclaim-check || true");
        expect(last).toContain("docker image rm curio-ci-reclaim-curio:check > /dev/null 2>&1 || true");
    });
});
