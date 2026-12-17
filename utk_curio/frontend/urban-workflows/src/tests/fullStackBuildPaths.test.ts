/**
 * A change to anything the Full stack build builds or reads starts it.
 *
 * .github/workflows/docker-compose.yml runs on a push or a pull request only
 * when a changed file matches the event's `paths` filter. A file the build
 * depends on that the filter misses can change with no build at all, and the
 * next unrelated change is the one whose build fails. What the image copies is
 * read from the Dockerfile; the files the jobs read from the checkout besides
 * are listed here with their readers. The backend suite runs in the CI image,
 * which ships neither the workflow nor the Dockerfile, so this check lives here.
 */
import * as fs from "fs";
import * as path from "path";
import { REPO_ROOT, copiedIntoTheImage, fileIn, pathsFilters, startsARun } from "./_support/workflowPaths";

const WORKFLOW = ".github/workflows/docker-compose.yml";
const EVENTS = ["push", "pull_request"];

/** Files the jobs read from the checkout that the image does not copy, and their readers. */
const READ_FROM_THE_CHECKOUT: Array<[string, string]> = [
    [".nvmrc", "setup-node in jest and preview-runner, and scripts/check_node_pins.py"],
    [".node-version", "scripts/check_node_pins.py"],
    ["docker/docker-compose.deploy.yml", "test-gpu's check of the production deploy configuration"],
    ["docker/docker-compose.bucket-mounts.yml", "the bucket-mounts job and bucketMountsOverlay.test.ts"],
    ["docker/docker-compose.ci-bucket-mounts.yml", "the bucket-mounts job"],
    ["docker/docker-compose.ci-searxng.yml", "the bucket-mounts job and deployWebSearch.test.ts"],
    ["docker/docker-compose.searxng.yml", "the bucket-mounts job, searxngOverlay.test.ts and deployWebSearch.test.ts"],
];

describe(`the paths filters of ${WORKFLOW}`, () => {
    const filters = pathsFilters(WORKFLOW);
    const patterns = (event: string) => filters.get(event) ?? [];

    test("push and pull_request each have one, and the same one", () => {
        for (const event of EVENTS) {
            // Read as text: next to no paths means the reading broke, not
            // that the build starts on nothing.
            expect(patterns(event)).toContain("utk_curio/**");
            expect(patterns(event).length).toBeGreaterThan(10);
        }
        expect(patterns("pull_request")).toEqual(patterns("push"));
    });

    test.each(EVENTS)("on %s, a change to anything the image copies starts a build", (event) => {
        const copied = copiedIntoTheImage();
        expect(copied.length).toBeGreaterThan(10);
        expect(copied.filter((source) => !startsARun(fileIn(source), patterns(event)))).toEqual([]);
    });

    const readers = EVENTS.flatMap((event) =>
        READ_FROM_THE_CHECKOUT.map(([file, reader]): [string, string, string] => [event, file, reader]),
    );
    test.each(readers)("on %s, a change to %s starts a build (read by %s)", (event, file) => {
        expect(startsARun(file, patterns(event))).toBe(true);
    });

    // docker/ holds the image's Dockerfile and its ignore file, which shape
    // every job's image, and the compose files of the jobs' stacks, the deploy
    // configuration test-gpu checks and the services the bucket-mounts job
    // starts.
    test.each(EVENTS)("on %s, a change to any file in docker/ starts a build", (event) => {
        const files = fs.readdirSync(path.join(REPO_ROOT, "docker")).map((name) => `docker/${name}`);
        expect(files).toEqual(expect.arrayContaining(["docker/Dockerfile", "docker/Dockerfile.dockerignore", "docker/docker-compose.yml"]));
        expect(files.filter((file) => !startsARun(file, patterns(event)))).toEqual([]);
    });

    // launcherFlagsInGuides.test.ts reads every guide, solveStopReasonsDocs.test.ts
    // docs/ARCHITECTURE.md, and the e2e examples checks docs/README.md.
    test.each(EVENTS)("on %s, a change to a guide under docs/ starts a build", (event) => {
        const guides = fs
            .readdirSync(path.join(REPO_ROOT, "docs"))
            .filter((name) => name.endsWith(".md"))
            .map((name) => `docs/${name}`);
        expect(guides.length).toBeGreaterThan(5);
        expect(guides.filter((file) => !startsARun(file, patterns(event)))).toEqual([]);
    });

    // ciSparseCheckout.test.ts reads every workflow, and the deploy and CI
    // tests pin lines of deploy.yml, bump-version.yml, skill-evals.yml and
    // weekly-flake-hunt.yml: a change to one that starts no build leaves its
    // failure to the next unrelated PR's Jest.
    test.each(EVENTS)("on %s, a change to any workflow starts a build", (event) => {
        const workflows = fs
            .readdirSync(path.join(REPO_ROOT, ".github", "workflows"))
            .filter((name) => /\.ya?ml$/.test(name))
            .map((name) => `.github/workflows/${name}`);
        expect(workflows.length).toBeGreaterThan(5);
        expect(workflows.filter((file) => !startsARun(file, patterns(event)))).toEqual([]);
    });
});
