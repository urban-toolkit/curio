/**
 * A hosted stack is no test rig: no file it is deployed from names
 * `--testing` or `CURIO_TESTING`, the switch of a test rig, on which
 * `create_app` registers the test-only routes under `/api/testing` and
 * `/internal/testing`. deploy.yml stacks the compose files below and each
 * stack's site file, which it writes from its own text. The backend suite
 * runs in the image, which ships no compose file, so this check lives here.
 */
import { read } from "./_support/workflowPaths";

const DEPLOY_FILES = [
    "docker/docker-compose.yml",
    "docker/docker-compose.deploy.yml",
    "docker/docker-compose.searxng.yml",
    "docker/docker-compose.bucket-mounts.yml",
    "docker/Dockerfile",
    ".github/workflows/deploy.yml",
];

test.each(DEPLOY_FILES)("%s names neither --testing nor CURIO_TESTING", (file) => {
    const naming = read(file)
        .split("\n")
        .filter((line) => line.includes("--testing") || line.includes("CURIO_TESTING"));
    expect(naming).toEqual([]);
});

test("every compose file deploy.yml stacks is one of them", () => {
    const stacked = read(".github/workflows/deploy.yml")
        .split("\n")
        .filter((line) => /\bCOMPOSE_FILE=/.test(line))
        .flatMap((line) => line.replace(/^.*\bCOMPOSE_FILE=/, "").trim().split(":"))
        .filter((part) => part !== "$COMPOSE_FILE" && part !== "$site")
        .map((part) => part.replace(/^\$compose_dir\//, "docker/"));
    expect(stacked.length).toBeGreaterThan(0);
    expect(stacked.filter((file) => !DEPLOY_FILES.includes(file))).toEqual([]);
});
