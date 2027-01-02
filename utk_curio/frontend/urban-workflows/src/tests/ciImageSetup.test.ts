/**
 * CI's image holds what `curio.py setup --with-examples` installs; the
 * deploy's image does not change.
 *
 * The Dockerfile's CURIO_CI_SETUP build argument adds those libraries. A CI
 * stack boots with CURIO_SKIP_DEP_INSTALL=1 and installs nothing, so a CI
 * overlay that skips the install must also build the CI image, and
 * build-image must pass the argument. The deploy builds from
 * docker-compose.yml and docker-compose.deploy.yml, which pass neither. A job
 * that runs `scripts/test.sh --skip-setup` on the runner, not in the
 * container, first copies the image's packages there. The backend suite runs
 * in the image, which ships no compose file or workflow, so this check lives
 * here. Nor does any start with the examples that CI makes download what they
 * need, their models' weights among it.
 *
 * build-image's image has torch's CPU build (the Dockerfile's CURIO_TORCH):
 * every job that pulls it runs on a CPU, and the CUDA build's layer was 7.5 GB
 * of its 11.6 GB, on each of up to 44 arcade runners at once. The images built
 * by test-gpu and test-gpu-stress, the only jobs that build their own, and
 * the deploy's keep the CUDA build.
 *
 * No CI image outlives its job on a self-hosted runner: the image was about
 * 17 GB on disk, and the 44 arcade runners share one disk, which the images
 * they kept between jobs filled on 11-08. So every job that pulls, builds or
 * takes an image there runs scripts/ci_image_cleanup.sh (tested in the backend
 * suite) at its end whatever its steps did, through stop-stack or a step of its own,
 * and its first step removes what a job ended before its cleanup left. On a
 * GitHub-hosted runner start-stack and build-image make room for the image
 * first (scripts/ci_disk.sh, tested in the backend suite).
 *
 * On an arcade runner those packages are the image's own folder, mounted in
 * place by a helper container (scripts/ci_image_python.sh, tested in the
 * backend suite): copied, they were 9.4 GB of disk writes per job, and a run
 * starts up to 15 such jobs at once on arcade's one disk. The helper holds its
 * image and the mount holds its files, so every job that takes them on a
 * self-hosted runner lets them go, and stop-stack does so before the image
 * cleanup.
 *
 * Each arcade runner has a Docker daemon of its own, so each job writes the
 * whole image to the disk the runners share, and 16 to 25 pulls at once slowed
 * every `docker run` there from 3 s to 13 (11-15). So the pull, start-stack's,
 * takes one of a few image slots the server's runners share first
 * (scripts/ci_image_slots.py, tested in the backend suite).
 *
 * That script also tries a pull again when the registry fails it: on 11-17
 * GitHub's registry reset two pulls of one run 5 s apart (run 44017255256),
 * start-stack's in e2e-desktop (10) and test-desktop-stress's own, and each
 * lost its job before any test ran. So every pull of the CI image in the Full
 * stack build goes through it, and no step of a job runs, creates or uses the
 * image before the job has pulled it so: a `docker run` or a `docker create`
 * of an image the daemon lacks pulls it itself, once, with no slot, as
 * build-image's collection on a filtered run did through image-env and the
 * unit suite's listing.
 */
import * as fs from "fs";
import * as path from "path";
import { read, REPO_ROOT } from "./_support/workflowPaths";

const WORKFLOW = ".github/workflows/docker-compose.yml";
const CI_OVERLAYS = [
    "docker/docker-compose.ci.yml",
    "docker/docker-compose.ci-isolated.yml",
    "docker/docker-compose.ci-exec-user.yml",
    "docker/docker-compose.ci-stress.yml",
    "docker/docker-compose.ci-builds.yml",
];
const DEPLOY_FILES = ["docker/docker-compose.yml", "docker/docker-compose.deploy.yml", ".github/workflows/deploy.yml"];

/** The workflow's jobs, keyed by name, as the text under `jobs:`. */
function jobs(): Map<string, string> {
    const text = read(WORKFLOW);
    const body = text.slice(text.search(/^jobs:\s*$/m));
    const found = new Map<string, string>();
    for (const block of body.split(/^(?= {2}[a-z0-9-]+:\s*$)/m).slice(1)) {
        found.set(block.trim().split(":")[0], block);
    }
    return found;
}

describe("CI's image and the deploy's", () => {
    test.each(CI_OVERLAYS)("%s builds the CI image and boots installing nothing", (file) => {
        const text = read(file);
        expect(text).toMatch(/^ {6}args:\n {8}CURIO_CI_SETUP: "1"$/m);
        expect(text).toMatch(/^ {6}- CURIO_SKIP_DEP_INSTALL=1$/m);
    });

    test.each(DEPLOY_FILES)("%s passes neither", (file) => {
        const text = read(file);
        expect(text).not.toContain("CURIO_CI_SETUP");
        expect(text).not.toContain("CURIO_SKIP_DEP_INSTALL");
    });

    test("no start with the examples that CI makes downloads what they need", () => {
        // Such a start brings their models' weights too, several GB, unless it runs
        // with --testing or installs nothing (utk_curio/cli/example_downloads.py).
        const files = (folder: string, ending: string) =>
            fs
                .readdirSync(path.join(REPO_ROOT, folder))
                .filter((name) => name.endsWith(ending))
                .map((name) => `${folder}/${name}`);
        const uncommented = (file: string) => read(file).replace(/^\s*#.*$/gm, "");
        // A compose file holds one start, a script or a workflow one on each line.
        const composed = files("docker", ".yml")
            .filter((file) => file !== "docker/docker-compose.deploy.yml")
            .map(uncommented);
        const actions = fs
            .readdirSync(path.join(REPO_ROOT, ".github/actions"))
            .flatMap((name) => files(`.github/actions/${name}`, ".yml"));
        const scripted = [...files("scripts", ".sh"), ...files(".github/workflows", ".yml"), ...actions].flatMap(
            (file) =>
                uncommented(file)
                    .replace(/\\\n/g, " ")
                    .split("\n")
                    .filter((line) => /\bcurio(\.py"?)? start\b/.test(line)),
        );
        const withExamples = [...composed, ...scripted].filter((start) => start.includes("--with-examples"));
        expect(withExamples.length).toBeGreaterThanOrEqual(7);
        expect(withExamples.filter((start) => !/--testing\b|CURIO_SKIP_DEP_INSTALL=1/.test(start))).toEqual([]);
    });

    test("the Dockerfile builds the deploy's image unless asked", () => {
        expect(read("docker/Dockerfile")).toMatch(/^ARG CURIO_CI_SETUP=0$/m);
    });

    test("build-image builds the CI image, with torch's CPU build", () => {
        expect(jobs().get("build-image")).toMatch(/^ {10}build-args: \|\n {12}CURIO_CI_SETUP=1\n {12}CURIO_TORCH=cpu$/m);
    });

    test("the Dockerfile builds torch for CUDA unless asked", () => {
        expect(read("docker/Dockerfile")).toMatch(/^ARG CURIO_TORCH=cuda$/m);
    });

    test.each([...CI_OVERLAYS, "docker/docker-compose.ci-shards.yml", ...DEPLOY_FILES])(
        "%s keeps torch's CUDA build",
        (file) => {
            expect(read(file)).not.toContain("CURIO_TORCH");
        },
    );

    test("the jobs that build their own image are the GPU jobs", () => {
        const building = Array.from(jobs())
            .filter(([, job]) => /docker compose -p \S+ build/.test(job))
            .map(([name]) => name);
        expect(building.sort()).toEqual(["test-gpu", "test-gpu-stress"]);
    });

    test("a job that runs test.sh --skip-setup on the runner takes the image's packages first", () => {
        const onTheRunner = Array.from(jobs()).filter(
            ([, job]) => /scripts\/test\.sh[^\n]*--skip-setup/.test(job) && !/exec -T[^\n]*\\\n[\s\S]*?scripts\/test\.sh/.test(job),
        );
        // build-image lists a filtered run's selected e2e tests the way the e2e jobs collect them.
        expect(onTheRunner.map(([name]) => name).sort()).toEqual([
            "build-image",
            "e2e-desktop",
            "test-gpu",
            "test-isolated",
        ]);
        const without = onTheRunner
            .filter(([, job]) => !/runner-env: "true"|uses: \.\/\.github\/actions\/image-env/.test(job))
            .map(([name]) => name);
        expect(without).toEqual([]);
    });
});

describe("The image's Python packages on the runner", () => {
    const IMAGE_ENV = ".github/actions/image-env/action.yml";
    const STOP_STACK = ".github/actions/stop-stack/action.yml";

    test("image-env takes them through the script, which mounts them in place on arcade", () => {
        const action = read(IMAGE_ENV);
        expect(action).toContain('run: bash "$GITHUB_WORKSPACE/scripts/ci_image_python.sh" take "$IMAGE"');
        expect(action).not.toContain("docker cp");
        const script = read("scripts/ci_image_python.sh");
        expect(script).toContain("--mount \"type=bind,source=$site,target=/mnt/site,bind-propagation=rshared\"");
        expect(script).toContain("mount --bind -o ro $SITE_IN_IMAGE /mnt/site");
    });

    test("stop-stack lets them go before it removes images", () => {
        const text = read(STOP_STACK);
        const release = text.indexOf('bash "$GITHUB_WORKSPACE/scripts/ci_image_python.sh" release');
        expect(release).toBeGreaterThan(-1);
        expect(release).toBeLessThan(text.indexOf('bash "$GITHUB_WORKSPACE/scripts/ci_image_cleanup.sh"'));
    });

    test("every job that takes them on a self-hosted runner lets them go, whatever its steps did", () => {
        const taking = Array.from(jobs()).filter(([, job]) =>
            /runner-env: "true"|uses: \.\/\.github\/actions\/image-env/.test(job),
        );
        expect(taking.map(([name]) => name).sort()).toEqual([
            "build-image",
            "e2e-desktop",
            "test-desktop-stress",
            "test-gpu",
            "test-gpu-stress",
            "test-isolated",
        ]);
        // test-desktop-stress runs on a fresh GitHub-hosted runner, which copies them.
        const selfHosted = taking.filter(([, job]) => !/^ {4}runs-on: ubuntu-latest$/m.test(job));
        expect(selfHosted.map(([name]) => name)).not.toContain("test-desktop-stress");
        const holding = selfHosted
            .filter(
                ([, job]) =>
                    !/uses: \.\/\.github\/actions\/stop-stack\n {8}if: always\(\)/.test(job) &&
                    !/if: always\(\)[^\n]*\n {8}run: \|\n {10}bash scripts\/ci_image_python\.sh release$/m.test(job),
            )
            .map(([name]) => name);
        expect(holding).toEqual([]);
    });
});

describe("No CI image outlives its job on a self-hosted runner", () => {
    const START_STACK = ".github/actions/start-stack/action.yml";
    const STOP_STACK = ".github/actions/stop-stack/action.yml";
    /** A step that pulls, builds or takes the CI image. */
    const PLACES_AN_IMAGE = /uses: \.\/\.github\/actions\/(start-stack|image-env)|runner-env: "true"|docker compose -p \S+ build|docker pull/;
    const STOP_STACK_ALWAYS = /uses: \.\/\.github\/actions\/stop-stack\n {8}if: always\(\)/;
    const CLEANUP_ALWAYS = /if: always\(\)[^\n]*\n {8}run: \|\n(?: {10}[^\n]*\n)*? {10}[^\n]*bash scripts\/ci_image_cleanup\.sh/;

    /** The jobs that can put a CI image on a self-hosted runner's daemon. */
    function placing(): [string, string][] {
        return Array.from(jobs()).filter(
            ([, job]) => PLACES_AN_IMAGE.test(job) && !/^ {4}runs-on: ubuntu-latest$/m.test(job),
        );
    }

    test("stop-stack runs the cleanup script", () => {
        expect(read(STOP_STACK)).toContain('bash "$GITHUB_WORKSPACE/scripts/ci_image_cleanup.sh"\n');
    });

    test("every job that puts a CI image on a self-hosted daemon removes it at its end, whatever its steps did", () => {
        expect(placing().map(([name]) => name).sort()).toEqual([
            "build-image",
            "e2e-desktop",
            "test-exec-user",
            "test-gpu",
            "test-gpu-stress",
            "test-isolated",
            "unit",
        ]);
        const keeping = placing()
            .filter(([, job]) => !STOP_STACK_ALWAYS.test(job) && !CLEANUP_ALWAYS.test(job))
            .map(([name]) => name);
        expect(keeping).toEqual([]);
    });

    test("each job of skill-evals, which pulls main's image on an arcade runner, removes it at its end", () => {
        const jobs = read(".github/workflows/skill-evals.yml").split(/^ {2}(?=[a-z-]+:$)/m).slice(-3);
        expect(jobs.map((job) => job.split(":", 1)[0])).toEqual(["evaluate", "visual", "builds"]);
        for (const job of jobs) expect(job).toMatch(STOP_STACK_ALWAYS);
    });

    test("each such job's first step removes the CI images a job ended before its cleanup left", () => {
        const text = read(WORKFLOW);
        const start = text.indexOf("- &reclaim");
        const reclaim = text.slice(start, text.indexOf("- name: ", start + 1));
        expect(reclaim).toContain('grep -E "^(curio-ci(-[a-z-]+)?-curio|ghcr\\.io/${GITHUB_REPOSITORY,,}-ci):"');
        expect(reclaim).toContain("| xargs -r docker image rm > /dev/null 2>&1 || true");
        expect(reclaim).not.toMatch(/docker image rm -f|docker rmi/);
        const late = placing()
            .filter(([, job]) => !/^ {4}steps:\n(?: {6}#[^\n]*\n)* {6}- [&*]reclaim$/m.test(job))
            .map(([name]) => name);
        expect(late).toEqual([]);
    });

    test("no job says whether it has an image of its own any more", () => {
        for (const file of [WORKFLOW, ".github/workflows/skill-evals.yml", START_STACK, STOP_STACK, "scripts/ci_image_cleanup.sh"]) {
            expect([file, read(file).includes("CURIO_CI_OWN_IMAGE")]).toEqual([file, false]);
        }
    });

    test("start-stack and build-image make room on a GitHub-hosted runner before the image comes", () => {
        const startStack = read(START_STACK);
        const drop = startStack.indexOf("bash scripts/ci_disk.sh drop-tools");
        expect(drop).toBeGreaterThan(-1);
        expect(drop).toBeLessThan(startStack.indexOf('python3 scripts/ci_image_slots.py pull "$IMAGE"'));
        expect(startStack.indexOf("bash scripts/ci_disk.sh wait-tools")).toBeGreaterThan(
            startStack.indexOf("did not become healthy"),
        );
        const buildImage = jobs().get("build-image") ?? "";
        const dropBeforeBuild = buildImage.indexOf("bash scripts/ci_disk.sh drop-tools");
        expect(dropBeforeBuild).toBeGreaterThan(-1);
        expect(dropBeforeBuild).toBeLessThan(buildImage.indexOf("uses: docker/build-push-action"));
    });

    test("stop-stack says how much disk was free at the job's end, before the teardown", () => {
        const text = read(STOP_STACK);
        const free = text.indexOf('scripts/ci_disk.sh" free');
        expect(free).toBeGreaterThan(-1);
        expect(free).toBeLessThan(text.indexOf('docker compose -p "$PROJECT" down'));
    });
});

describe("Whole images take turns on the disk arcade's runners share", () => {
    const START_STACK = ".github/actions/start-stack/action.yml";
    /** A line that pulls an image itself, outside the slots. */
    const OWN_PULL = /^\s*docker pull /m;

    test("start-stack pulls the image in one of the server's image slots", () => {
        const startStack = read(START_STACK);
        expect(startStack).toContain('python3 scripts/ci_image_slots.py pull "$IMAGE"\n');
        expect(startStack).not.toMatch(OWN_PULL);
    });

    test("no job that can run on a self-hosted runner pulls an image but through start-stack", () => {
        const pulling = Array.from(jobs())
            .filter(([, job]) => OWN_PULL.test(job) && !/^ {4}runs-on: ubuntu-latest$/m.test(job))
            .map(([name]) => name);
        expect(pulling).toEqual([]);
    });
});

describe("A pull of the CI image is tried again when the registry fails it", () => {
    const THROUGH_THE_SCRIPT = 'python3 scripts/ci_image_slots.py pull "$IMAGE"\n';
    /** A line that pulls an image itself, anywhere on it, unless the line is a comment. */
    const BARE_PULL = /^(?!\s*#).*\bdocker (?:image )?pull\b/;

    /** The Full stack build and every action of this repository it can use. */
    function filesWithSteps(): string[] {
        const actions = fs
            .readdirSync(path.join(REPO_ROOT, ".github", "actions"))
            .flatMap((name) => ["action.yml", "action.yaml"].map((file) => `.github/actions/${name}/${file}`))
            .filter((file) => fs.existsSync(path.join(REPO_ROOT, file)));
        return [WORKFLOW, ...actions];
    }

    test("no step of the Full stack build or of its actions runs a bare docker pull", () => {
        const files = filesWithSteps();
        expect(files).toContain(".github/actions/start-stack/action.yml");
        const bare: string[] = [];
        for (const file of files) {
            read(file)
                .split("\n")
                .forEach((line, index) => {
                    if (BARE_PULL.test(line)) bare.push(`${file}:${index + 1}: ${line.trim()}`);
                });
        }
        expect(bare).toEqual([]);
    });

    test("test-desktop-stress pulls the image through ci_image_slots.py pull, as start-stack does", () => {
        expect(read(".github/actions/start-stack/action.yml")).toContain(THROUGH_THE_SCRIPT);
        expect(jobs().get("test-desktop-stress")).toContain(THROUGH_THE_SCRIPT);
    });
});

describe("No job uses the CI image before it has pulled it through ci_image_slots.py", () => {
    const START_STACK = ".github/actions/start-stack/action.yml";
    const IMAGE_ENV = ".github/actions/image-env/action.yml";
    const PULL = 'python3 scripts/ci_image_slots.py pull "$IMAGE"';
    /** build-image's image as a job names it: its output, or within build-image its naming step's. */
    const CI_IMAGE = /^\$\{\{ (?:needs\.build-image|steps\.name)\.outputs\.image \}\}$/;
    /** A command that starts a container from $IMAGE, or tags it. */
    const STARTS_IT = /\bdocker (?:run|create|tag)\b.*"\$\{?IMAGE\}?"/;

    /** A text's lines, each backslash continuation joined to the line after it, comments left out. */
    function commands(text: string): string[] {
        return text
            .replace(/\\\n/g, " ")
            .split("\n")
            .filter((line) => !/^\s*#/.test(line));
    }

    /** A key's value at this indent, as the first `key: value` line there gives it. */
    function valueAt(text: string, indent: number, key: string): string {
        const found = new RegExp(`^ {${indent}}${key}: (.+)$`, "m").exec(text);
        return found ? found[1].trim() : "";
    }

    /** A step's own key, on the step's first line or below it. */
    function field(step: string, key: string): string {
        const found = new RegExp(`^ {6}- ${key}: (.+)$|^ {8}${key}: (.+)$`, "m").exec(step);
        return found ? (found[1] ?? found[2] ?? "").trim() : "";
    }

    interface ImageStep {
        title: string;
        /** The line of the step that pulls build-image's image through the script, or -1. */
        pullsAt: number;
        /** The line of the step that runs, creates or tags it, or -1. */
        usesAt: number;
    }

    /**
     * Each job's steps in order: where each pulls build-image's image through
     * the script, itself or through start-stack, and where it runs, creates
     * or tags it, itself or through image-env. Steps are read in order, their
     * `if:` conditions aside.
     */
    function imageSteps(): Map<string, ImageStep[]> {
        const found = new Map<string, ImageStep[]>();
        for (const [name, job] of jobs()) {
            const start = job.search(/^ {4}steps:\s*$/m);
            if (start < 0) continue;
            const jobImage = valueAt(job.slice(0, start), 6, "IMAGE");
            const steps = job
                .slice(start)
                .split(/^(?= {6}- )/m)
                .slice(1)
                .map((step): ImageStep => {
                    const action = field(step, "uses");
                    const asImage = CI_IMAGE.test(valueAt(step, 10, "IMAGE") || jobImage);
                    const lines = commands(step);
                    let pullsAt = asImage ? lines.findIndex((line) => line.includes(PULL)) : -1;
                    let usesAt = asImage ? lines.findIndex((line) => STARTS_IT.test(line)) : -1;
                    const ofTheImage = CI_IMAGE.test(valueAt(step, 10, "image"));
                    if (action === "./.github/actions/start-stack" && ofTheImage) pullsAt = 0;
                    if (action === "./.github/actions/image-env" && ofTheImage) usesAt = 0;
                    return { title: field(step, "name") || action || step.trim().split("\n")[0], pullsAt, usesAt };
                });
            found.set(name, steps);
        }
        return found;
    }

    test("no job runs, creates or uses it before it has pulled it through ci_image_slots.py, itself or through start-stack", () => {
        // image-env starts a container from its image, so a job's image-env step uses it.
        expect(read(IMAGE_ENV)).toContain('ci_image_python.sh" take "$IMAGE"');
        const take = commands(read("scripts/ci_image_python.sh"));
        expect(take.some((line) => /\bdocker run\b.*"\$image"/.test(line))).toBe(true);
        expect(take.some((line) => /\bdocker create "\$image"/.test(line))).toBe(true);
        // start-stack pulls through the script before anything of its own uses the image.
        const startStack = read(START_STACK);
        const pull = startStack.indexOf(PULL);
        expect(pull).toBeGreaterThan(-1);
        const startStackUses = [
            'docker tag "$IMAGE"',
            'docker compose -p "${{ inputs.project }}" up',
            "uses: ./.github/actions/image-env",
        ];
        for (const use of startStackUses) {
            expect([use, startStack.indexOf(use) > pull]).toEqual([use, true]);
        }
        const steps = imageSteps();
        const users = Array.from(steps)
            .filter(([, list]) => list.some((step) => step.usesAt >= 0))
            .map(([name]) => name);
        expect(users.sort()).toEqual(["build-image", "test-desktop-stress"]);
        const early: string[] = [];
        for (const [name, list] of steps) {
            let pulled = false;
            for (const step of list) {
                const pulledFirst = pulled || (step.pullsAt >= 0 && step.pullsAt < step.usesAt);
                if (step.usesAt >= 0 && !pulledFirst) early.push(`${name}: ${step.title}`);
                if (step.pullsAt >= 0) pulled = true;
            }
        }
        expect(early).toEqual([]);
    });
});
