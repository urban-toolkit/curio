/**
 * The steps that need root on a host's files run in a throwaway container of
 * an image already on the machine, never pulled, so none asks a registry.
 *
 * The Deploy workflow's run in the image the stack's build just made, which
 * Compose names for the project and the service: the weights folder given to
 * root, curio-dev's wipe of its stores, and what a failing deploy prints of
 * the hand-over's log and of .curio/messages.log. A failed build ends the
 * deploy before any of them, so none lacks the image.
 *
 * The first steps of the Skill evaluations job and of the weekly flake hunt's
 * report job, on runners the Full stack build's jobs share, hand root-owned
 * files back with the lines of that workflow's reclaim step: a container of
 * the CI image the job that left them left too, and a warning naming a file
 * none handed back.
 */
import { codeLines, services, value } from "./_support/composeFile";
import { read } from "./_support/workflowPaths";

const DEPLOY = ".github/workflows/deploy.yml";
const SKILL_EVALS = ".github/workflows/skill-evals.yml";
const WEEKLY = ".github/workflows/weekly-flake-hunt.yml";
const BUILD = ".github/workflows/docker-compose.yml";
const HAND_BACK = 'echo "handing root-owned files back to the runner user"';

const deploy = read(DEPLOY);
/** Each stack's project and its job's text. */
const STACKS: [string, string][] = [
    ["curio-dev", deploy.split(/^ {2}deploy-dev:$/m)[1].split(/^ {2}deploy-stable:$/m)[0]],
    ["curio", deploy.split(/^ {2}deploy-stable:$/m)[1]],
];

/** The lines that hand root-owned files back, trimmed: from the echo that starts them to the `fi` after "every file here is the runner user's". */
function handBack(text: string): string[] {
    const lines = text.split("\n").map((line) => line.trim());
    const start = lines.indexOf(HAND_BACK);
    const end = lines.indexOf(`echo "every file here is the runner user's"`, start);
    expect([start > -1, end > start, lines[end + 1]]).toEqual([true, true, "fi"]);
    return lines.slice(start, end + 2);
}

/** The step of *text* that holds *needle*: from its `      - ` line to the next step's. */
function stepAround(text: string, needle: string): string {
    const at = text.indexOf(needle);
    expect(at).toBeGreaterThan(-1);
    const end = text.indexOf("\n      - ", at);
    return text.slice(text.lastIndexOf("\n      - ", at), end < 0 ? undefined : end);
}

describe("Root steps never pull an image", () => {
    test.each([DEPLOY, SKILL_EVALS, WEEKLY])("no line of %s runs alpine", (file) => {
        expect(codeLines(read(file)).filter((line) => /\balpine\b/.test(line))).toEqual([]);
    });

    test.each(STACKS)("%s names the image its build just made, as Compose names it", (project, job) => {
        const build = job.indexOf(`\n          docker compose -p ${project} build --no-cache\n`);
        const named = job.indexOf(`\n          curio_image=${project}-curio\n`);
        expect(build).toBeGreaterThan(-1);
        expect(named).toBeGreaterThan(build);
        expect(job.match(/^ *curio_image=/gm)).toHaveLength(1);
        // Nothing runs between the two.
        expect(codeLines(job.slice(build, named)).filter((line) => line.trim() !== "")).toEqual([
            `          docker compose -p ${project} build --no-cache`,
        ]);
    });

    test.each(STACKS)("%s runs each root step in that image, with --pull=never, once it is named", (project, job) => {
        const named = job.indexOf(`\n          curio_image=${project}-curio\n`);
        const own = [...job.matchAll(/^.*"\$curio_image".*$/gm)].filter((match) => !/^\s*#/.test(match[0]));
        // The weights folder, the hand-over's log, isolation, node memory and
        // the bucket mounts, and on curio-dev its wipe.
        expect(own).toHaveLength(project === "curio-dev" ? 6 : 5);
        for (const match of own) {
            expect(match[0]).toMatch(/^ +docker run --rm --pull=never -v \S+ (-w \/\w+ )?"\$curio_image" /);
            expect(match.index).toBeGreaterThan(named);
        }
        if (project === "curio-dev") {
            expect(job).toContain(
                '\n          docker run --rm --pull=never -v "$PWD:/work" -w /work "$curio_image" rm -rf instance .curio $published\n',
            );
        }
        // The one other container: the AppArmor check, in the bucket mount
        // service's own image, which the deploy pulls when it is missing.
        const others = codeLines(job).filter((line) => line.includes("docker run ") && !line.includes('"$curio_image"'));
        expect(others).toEqual([expect.stringContaining('--entrypoint /bin/true "$mounts_image"')]);
    });

    test("Compose names the image for the project and the service: no file the deploy composes names one for curio", () => {
        for (const file of [
            "docker/docker-compose.yml",
            "docker/docker-compose.deploy.yml",
            "docker/docker-compose.bucket-mounts.yml",
        ]) {
            const curio = services(file).get("curio");
            expect([file, curio === undefined]).toEqual([file, false]);
            expect([file, value(curio ?? [], "image")]).toEqual([file, undefined]);
        }
        expect(read("docker/docker-compose.yml")).toMatch(/^ {2}curio:\n {4}build:\n/m);
        expect(services("docker/docker-compose.searxng.yml").has("curio")).toBe(false);
        // The site file each stack writes names none either.
        expect(codeLines(deploy).filter((line) => /^\s+image:/.test(line))).toEqual([]);
    });

    test("the image runs a command as root: the Dockerfile sets no user and no entrypoint", () => {
        const dockerfile = codeLines(read("docker/Dockerfile"));
        expect(dockerfile.filter((line) => /^\s*(USER|ENTRYPOINT)\b/.test(line))).toEqual([]);
    });

    test.each([SKILL_EVALS, WEEKLY])("%s hands root-owned files back with reclaim's lines, before its checkout", (file) => {
        const text = read(file);
        const build = read(BUILD);
        const reclaim = stepAround(build, "- &reclaim");
        expect(text.split(HAND_BACK)).toHaveLength(2);
        expect(handBack(text)).toEqual(handBack(reclaim));
        // The checkout cannot remove a root-owned file, so they go first, in
        // the workspace, with bash, which reads the repository's name lower-cased.
        expect(text.indexOf(HAND_BACK)).toBeLessThan(text.indexOf("uses: actions/checkout"));
        const step = stepAround(text, HAND_BACK);
        expect(step).toContain("\n        working-directory: ${{ github.workspace }}\n");
        expect(step).toContain("\n        shell: bash\n");
        expect(step).toContain('docker run --rm --pull=never -v "$PWD:/w" -w /w "$image" chown');
    });
});
