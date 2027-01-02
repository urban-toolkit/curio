/**
 * The Skill evaluations workflow's agents search the web through the service
 * dev and stable search through (docker-compose.searxng.yml), not Curio's
 * default. Once main's image is pulled, and only when the run measures
 * something, the job makes the service's key as the deploy makes it
 * (owner-only, random, printed nowhere), starts the service in the job's own
 * compose project, and asks the URL dev and stable give Curio's
 * --agent-search-url from a container of that image on the service's network
 * (scripts/searxng/check.py, the deploy's own check): no JSON answer ends the
 * job there, with the service's last lines, and no results only warns. The
 * evaluations' container joins the same network and gets the URL by name, as
 * CURIO_SEARCH_URL, which every worker's web.search reads, with the words the
 * report names that search with. The service stops at the job's end whatever
 * happened, and the next job's first step removes what a cancelled job left of
 * it, its network among it, as the Full stack build's first step does. The
 * files are read as text, as deployWebSearch.test.ts reads them.
 *
 * The workflow's second job runs the visual set, no agent of which searches the
 * web, so it starts no search. It repeats the first job's own steps by their
 * YAML anchors, and so does its third, which has models build whole dataflows
 * on a Curio in its container. The scope a run is started with picks one of
 * the three. Agents write code that runs in the third, so the models' key is
 * held by two of its steps alone, and by none when no model is asked.
 */
import * as fs from "fs";
import * as path from "path";
import { scalars, services } from "./_support/composeFile";
import { copiedIntoTheImage, read, REPO_ROOT } from "./_support/workflowPaths";

const WORKFLOW = ".github/workflows/skill-evals.yml";
const DEPLOY = ".github/workflows/deploy.yml";
const BUILD = ".github/workflows/docker-compose.yml";
const OVERLAY = "docker/docker-compose.searxng.yml";
const CHECK = "scripts/searxng/check.py";
const KEY_FILE = ".secrets/searxng.env";
/** The compose commands of the job's web search: its own project, the overlay alone. */
const SEARCH = `docker compose -p "$PROJECT" -f ${OVERLAY}`;
const UP = `${SEARCH} up -d --wait --wait-timeout 120`;
const DOWN = `${SEARCH} down -v --remove-orphans`;
/** The service's network, which compose names after the project. */
const NETWORK = '--network "${PROJECT}_default"';
const LABEL = '--label "com.docker.compose.project=$PROJECT"';
/** The step gate of every step that needs a scope. */
const MEASURES = "steps.scope.outputs.skill_evals != ''";
/** How the deploy makes each stack's key, line by line. */
const MAKE = [
    `if [ ! -s ${KEY_FILE} ]; then`,
    "(",
    "umask 077",
    "mkdir -p .secrets",
    `printf 'SEARXNG_SECRET=%s\\n' "$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \\n')" > ${KEY_FILE}.new`,
    `mv ${KEY_FILE}.new ${KEY_FILE}`,
    ")",
    "fi",
];

const text = read(WORKFLOW);

/** The lines of the workflow's job *name*, to the next job's or the file's end. */
function jobLines(name: string): string[] {
    const lines = text.split("\n");
    const start = lines.indexOf(`  ${name}:`);
    expect([name, start > -1]).toEqual([name, true]);
    const next = lines.findIndex((line, i) => i > start && /^ {2}[a-z-]+:$/.test(line));
    return lines.slice(start, next < 0 ? undefined : next);
}

/** The URL dev and stable give Curio's --agent-search-url: deploy.yml's search_url, the same in every job. */
function deployedSearchUrl(): string {
    const urls = [...read(DEPLOY).matchAll(/^ +search_url='([^']+)'$/gm)].map((match) => match[1]);
    expect(urls.length).toBeGreaterThan(0);
    expect(new Set(urls).size).toBe(1);
    return urls[0];
}

/** The job's own `env:` value of *name*, unquoted. */
function jobEnv(name: string): string | undefined {
    const lines = jobLines("evaluate");
    const start = lines.indexOf("    env:");
    const end = lines.indexOf("    steps:");
    expect([start > -1, end > start]).toEqual([true, true]);
    for (const line of lines.slice(start + 1, end)) {
        const match = new RegExp(`^ {6}${name}:\\s*(.+)$`).exec(line);
        if (match) return match[1].trim().replace(/^(["'])(.*)\1$/, "$2");
    }
    return undefined;
}

/** A job's steps in order, each its lines from its `- ` line to the next step's, whole-line comments left out. */
function steps(job = "evaluate"): string[] {
    const lines = jobLines(job);
    const start = lines.indexOf("    steps:");
    expect(start).toBeGreaterThan(-1);
    const found: string[][] = [];
    for (const line of lines.slice(start + 1)) {
        if (/^\s*#/.test(line)) continue;
        if (/^ {6}- /.test(line)) found.push([line]);
        else found[found.length - 1]?.push(line);
    }
    return found.map((step) => step.join("\n"));
}

/** The one step that holds *needle*, by its place among the steps. */
function stepWith(needle: string): number {
    const all = steps();
    const places = all.flatMap((step, place) => (step.includes(needle) ? [place] : []));
    expect([needle, places.length]).toEqual([needle, 1]);
    return places[0];
}

/** A step's `if:`. */
const gate = (step: string): string | undefined => /^ {8}if: (.+)$/m.exec(step)?.[1].trim();

/** A step's own `env:` value of *name*. */
function stepEnv(step: string, name: string): string | undefined {
    const lines = step.split("\n");
    const start = lines.indexOf("        env:");
    if (start < 0) return undefined;
    for (const line of lines.slice(start + 1)) {
        if (line.trim() !== "" && line.length - line.trimStart().length <= 8) break;
        const match = new RegExp(`^ {10}${name}:\\s*(.+)$`).exec(line);
        if (match) return match[1].trim();
    }
    return undefined;
}

/** A step's shell lines with each `\` continuation joined to its line. */
const joined = (step: string): string[] => step.replace(/\\\n\s*/g, " ").split("\n");

/** The one command line of *step* that holds *needle*, continuations joined. */
function command(step: string, needle: string): string {
    const found = joined(step).filter((line) => line.includes(needle));
    expect([needle, found.length]).toEqual([needle, 1]);
    return found[0];
}

/** The lines of the `for project in $projects; do` loop of a first step, trimmed, to its `done`. */
function removalLoop(step: string): string[] {
    const lines = step.split("\n").map((line) => line.trim());
    const start = lines.indexOf("for project in $projects; do");
    expect(start).toBeGreaterThan(-1);
    return lines.slice(start, lines.indexOf("done", start) + 1);
}

describe("The skill evaluations' web search", () => {
    test("the job searches at the URL dev and stable give Curio, the overlay's service", () => {
        const url = deployedSearchUrl();
        expect(jobEnv("CURIO_SEARCH_URL")).toBe(url);
        expect([...services(OVERLAY).keys()]).toEqual(["searxng"]);
        expect(new URL(url.replace("{q}", "query")).hostname).toBe("searxng");
        // Its project is one the first step of the next job on the runner finds.
        expect(jobEnv("PROJECT")).toMatch(/^curio-ci-/);
    });

    test("the service starts in the job's own project once main's image is here, before any evaluation", () => {
        const all = steps();
        const pull = stepWith('docker tag "$image" "$PROJECT-curio"');
        const search = stepWith(UP);
        const evaluate = stepWith("python scripts/ci_skill_evals.py run");
        expect(pull).toBeLessThan(search);
        expect(search).toBeLessThan(evaluate);
        expect(gate(all[search])).toBe(MEASURES);
        expect(all[search]).toMatch(/^ {8}id: search$/m);
        expect(all[search]).toMatch(/^ {8}shell: bash$/m);
        // Every compose command of it names the project and the overlay alone.
        const composes = joined(all[search]).filter((line) => /docker compose /.test(line));
        expect(composes.length).toBeGreaterThan(1);
        for (const line of composes) expect(line).toContain(SEARCH);
        // Nothing gives the whole job a compose file, which stop-stack's own `down` would read.
        expect(jobEnv("COMPOSE_FILE")).toBeUndefined();
    });

    test("its key is made as the deploy makes it, owner-only, before any compose command reads it, and nothing prints it", () => {
        const deployLines = read(DEPLOY).split("\n").map((line) => line.trim());
        const made = deployLines.indexOf(MAKE[0]);
        expect(deployLines.slice(made, made + MAKE.length)).toEqual(MAKE);
        const step = steps()[stepWith(UP)];
        const lines = step.split("\n").map((line) => line.trim());
        const first = lines.indexOf(MAKE[0]);
        expect(first).toBeGreaterThan(-1);
        expect(lines.slice(first, first + MAKE.length)).toEqual(MAKE);
        expect(step.indexOf(MAKE[0])).toBeLessThan(step.indexOf("docker compose"));
        // No line reads the file back or prints the key, nothing prints the
        // merged configuration, which holds it, and no shell traces its lines.
        expect(text).not.toMatch(/\b(cat|less|more|head|tail|grep|sed|awk)\s+[^|\n]*\.secrets\/searxng\.env/);
        expect(text).not.toMatch(/<\s*\S*\.secrets\/searxng\.env/);
        expect(text).not.toMatch(/\$\{?SEARXNG_SECRET/);
        expect(text).not.toMatch(/docker compose[^\n]* config\b/);
        expect(text).not.toMatch(/\bset -[a-z]*x|\bxtrace\b|\bbash -[a-z]*x/);
    });

    test("from a container on the service's network the URL answers with JSON before any evaluation, or the job ends there", () => {
        const step = steps()[stepWith(UP)];
        const check = command(step, `python ${CHECK} "$CURIO_SEARCH_URL"`);
        expect(check).toContain("docker run --rm ");
        expect(check).toContain(NETWORK);
        expect(check).toContain(LABEL);
        // The image the evaluations run in, with this checkout's check.
        expect(check).toContain('-v "$PWD:/app:ro" -w /app "$PROJECT-curio"');
        expect(step.indexOf(UP)).toBeLessThan(step.indexOf(`python ${CHECK}`));
        // The service's last lines, then the one way out.
        expect(step).toContain(`${SEARCH} logs --no-color --tail=100 searxng || true\n`);
        expect(step.indexOf(`python ${CHECK}`)).toBeLessThan(step.indexOf(`${SEARCH} logs`));
        expect(step.match(/^ +exit 1$/gm)).toHaveLength(1);
        expect(step).toMatch(/echo "::error::[^\n]*"\n +[^\n]* logs --no-color --tail=100 searxng \|\| true\n +exit 1\n/);
        // No results anywhere in what the check printed only warns, as on the deploy.
        expect(step).toMatch(/^ +\*"results: 0,"\*\)\n +echo "::warning::[^\n]*"\n/m);
    });

    test("the evaluations' container joins the service's network and gets the URL and its name by name", () => {
        const all = steps();
        const evaluate = all[stepWith("python scripts/ci_skill_evals.py run")];
        const run = command(evaluate, '"$PROJECT-curio"');
        expect(run).toContain("docker run --rm --init ");
        expect(run).toContain(LABEL);
        expect(run).toContain(NETWORK);
        expect(run).toMatch(/ -e CURIO_SEARCH_URL /);
        expect(run).toMatch(/ -e CURIO_EVAL_SEARCH /);
        expect(evaluate).not.toContain("CURIO_SEARCH_URL=");
        // What the report names the search: the overlay's service and the image it pins.
        expect(stepEnv(evaluate, "CURIO_EVAL_SEARCH")).toBe("${{ steps.search.outputs.search }}");
        const search = all[stepWith(UP)];
        expect(search).toContain(`image="$(sed -n 's/^    image: //p' ${OVERLAY})"`);
        expect(search).toContain('echo "search=SearXNG ${image%%@*}" >> "$GITHUB_OUTPUT"');
        expect(read(OVERLAY).split("\n").filter((line) => /^ {4}image: searxng\/searxng:[^@\s]+@sha256:/.test(line))).toHaveLength(1);
    });

    test("the visual set's job starts no search, and takes the first job's own steps before it runs", () => {
        const visual = jobLines("visual").filter((line) => !/^\s*#/.test(line)).join("\n");
        expect(visual).not.toMatch(/searxng|CURIO_SEARCH_URL|CURIO_EVAL_SEARCH/);
        const all = steps("visual").map((step) => step.trim());
        expect(all[0]).toBe("- *reclaim");
        const own = all.findIndex((step) => step.includes("uses: ./.github/actions/image-env"));
        expect(all.slice(2, own)).toEqual(["mask", "scope", "written", "previous", "login", "image"].map((name) => `- *${name}`));
        // Chrome's GPU is asked before the first question, and the stack goes whatever happened.
        const gpu = all.findIndex((step) => step.includes("run: python utk_curio/tools/skill_eval_tab.py"));
        const run = all.findIndex((step) => step.includes("python scripts/ci_skill_evals.py run"));
        expect([own < gpu, gpu < run]).toEqual([true, true]);
        // Out of the image it pulled: the page its tabs open, and the packages its sandboxes' Node runs.
        const taken = all.findIndex((step) => step.includes("for path in utk_curio/frontend/urban-workflows/dist node_modules; do"));
        expect(all[taken]).toContain('docker cp "$cid:/app/$path" "$path"');
        expect([taken > own, taken < gpu, all.some((step) => step.startsWith("- uses: actions/setup-node@"))]).toEqual([true, true, true]);
        expect(all[all.length - 1]).toMatch(/^- uses: \.\/\.github\/actions\/stop-stack\n {8}if: always\(\)/);
        // Every step it repeats is one the first job names.
        for (const [, name] of visual.matchAll(/^ {6}- \*(\w+)$/gm)) expect(jobLines("evaluate")).toContain(`      - &${name}`);
    });

    test("each step of the visual set's job that starts the tool keeps its files in the runner's temporary folder", () => {
        const starts = /python (utk_curio\/tools\/skill_eval_tab\.py|scripts\/ci_skill_evals\.py run)/;
        const folders = steps("visual").filter((step) => starts.test(step)).map((step) => stepEnv(step, "TMPDIR"));
        expect(folders).toEqual(["${{ runner.temp }}", "${{ runner.temp }}"]);
        // The first job's run in a container, and go with it.
        expect(jobLines("evaluate").join("\n")).not.toContain("TMPDIR");
    });

    test("a run's scope picks one of the three jobs, whose artifacts and pages have names of their own", () => {
        const gates = ["evaluate", "visual", "builds"].map((name) => jobLines(name).find((line) => /^ {4}if: /.test(line))?.trim());
        const scopes = `contains(fromJSON('["visual", "visual-smoke", "visual-blind", "visual-capture"]'), inputs.scope)`;
        const builds = "startsWith(inputs.scope, 'builds')";
        expect(gates).toEqual([`if: \${{ !${scopes} && !${builds} }}`, `if: \${{ ${scopes} }}`, `if: \${{ ${builds} }}`]);
        const names = (job: string) => jobLines(job).filter((line) => /^ {6}(ARTIFACTS|PAGE): /.test(line)).map((line) => line.trim());
        expect(names("evaluate")).toEqual(["ARTIFACTS: skill-evals", "PAGE: curio-skill-evals-report.html"]);
        expect(names("visual")).toEqual(["ARTIFACTS: skill-evals-visual", "PAGE: curio-skill-evals-visual-report.html"]);
        expect(names("builds")).toEqual(["ARTIFACTS: skill-evals-builds", "PAGE: curio-builds-report.html"]);
    });

    test("the service stops at the job's end whatever happened, before the stack's teardown", () => {
        const all = steps();
        const evaluate = stepWith("python scripts/ci_skill_evals.py run");
        const stop = stepWith(DOWN);
        const teardown = stepWith("uses: ./.github/actions/stop-stack");
        expect(gate(all[stop])).toBe("always()");
        expect(evaluate).toBeLessThan(stop);
        expect(stop).toBeLessThan(teardown);
        expect(teardown).toBe(all.length - 1);
    });

    test("the next job's first step removes what a cancelled job left of the service, its network among it", () => {
        const all = steps();
        expect(stepWith("uses: actions/checkout")).toBe(1);
        const loop = removalLoop(all[0]);
        expect(loop).toContain('docker network ls -q --filter "$label" | xargs -r docker network rm');
        // The Full stack build's first step removes a stack the same way.
        const build = read(BUILD);
        const reclaim = build.slice(build.indexOf("- &reclaim"), build.indexOf("- name: ", build.indexOf("- &reclaim") + 1));
        expect(loop).toEqual(removalLoop(reclaim));
        expect(all[0]).toContain(`grep '^curio-ci'`);
    });
});

describe("The whole builds' job", () => {
    const STACK = "docker/docker-compose.ci-builds.yml";
    const IMAGE = "docker/Dockerfile.builds";
    /** What a step is gated on that hands out the models' endpoint: a scope that asks a model. */
    const ASKS = "steps.scope.outputs.asks == 'models'";
    const all = () => steps("builds");
    const place = (needle: string): number => {
        const places = all().flatMap((step, at) => (step.includes(needle) ? [at] : []));
        expect([needle, places.length]).toEqual([needle, 1]);
        return places[0];
    };

    test("a step holds the key only to probe the models or to scan what is kept, and none does when no model is asked", () => {
        const holding = all().filter((step) => step.includes("secrets.CURIO_EVAL_API_KEY"));
        expect(holding).toEqual([all()[place("ci_skill_evals.py endpoint")], all()[place("ci_skill_evals.py builds-report")]]);
        const [probe, scan] = holding;
        expect(gate(probe)).toBe(ASKS);
        expect(stepEnv(probe, "CURIO_EVAL_API_KEY")).toBe("${{ secrets.CURIO_EVAL_API_KEY }}");
        for (const name of ["CURIO_EVAL_BASE_URL", "CURIO_EVAL_API_KEY"]) {
            expect(stepEnv(scan, name)).toBe(`\${{ ${ASKS} && secrets.${name} || '' }}`);
        }
        // No job or step above them does, and the builds themselves hold neither.
        const job = jobLines("builds");
        expect(job.slice(0, job.indexOf("    steps:")).join("\n")).not.toContain("secrets.");
        expect(all()[place("ci_skill_evals.py build ")]).not.toContain("secrets.");
        // The one other step that reads the URL prints only what GitHub masks.
        expect(stepWith("python3 scripts/ci_skill_evals.py mask")).toBeGreaterThan(0);
    });

    test("Curio is told of the endpoint's file only once the models answered, and a stand-in lies there when none is asked", () => {
        const told = 'echo "CURIO_BUILDS_MODELS=--llm-endpoint-file /run/secrets/curio_llm_endpoint" >> "$GITHUB_ENV"';
        expect(all()[place(told)]).toContain("ci_skill_evals.py endpoint");
        expect(text.match(/CURIO_BUILDS_MODELS/g)).toHaveLength(1);
        const standIn = all()[place("planted in the place of the models' endpoint")];
        expect(gate(standIn)).toBe(`${MEASURES} && steps.scope.outputs.asks != 'models'`);
        expect(standIn).toMatch(/umask 077\n +echo "planted/);
        const stack = services(STACK).get("curio") ?? [];
        expect(stack).toContain("    command: ${CURIO_BUILDS_MODELS:-}");
        expect(scalars(stack, "entrypoint")).not.toContain("--llm-endpoint-file");
        expect(scalars(stack, "secrets")).toEqual(["curio_llm_endpoint"]);
        expect(read(STACK)).toMatch(/^secrets:\n {2}curio_llm_endpoint:\n {4}file: \$\{CURIO_LLM_ENDPOINT_FILE:\?/m);
        // Out of the checkout, and gone at the end whatever happened.
        expect(all()[place('echo "CURIO_LLM_ENDPOINT_FILE=$RUNNER_TEMP/curio-llm-endpoint" >> "$GITHUB_ENV"')]).toBeDefined();
        expect(gate(all()[place('run: rm -f "$RUNNER_TEMP/curio-llm-endpoint"')])).toBe("always()");
    });

    test("nothing is built before a node was seen refused the file, and nothing is uploaded before it was scanned", () => {
        const order = [
            'uses: ./.github/actions/start-stack', "utk_curio/sandbox/tests/live/test_exec_user_llm_endpoint.py",
            "utk_curio/tools/skill_eval_tab.py --page", "ci_skill_evals.py build ", "ci_skill_evals.py builds-report",
            "- *page", "- *results", "name: ${{ env.ARTIFACTS }}-logs", "- *tables", "uses: ./.github/actions/stop-stack",
        ].map(place);
        expect(order).toEqual([...order].sort((a, b) => a - b));
        expect(order[order.length - 1]).toBe(all().length - 1);
        for (const at of [order[4], order[7]]) expect(gate(all()[at])).toBe(`always() && ${MEASURES}`);
        expect(gate(all()[order[order.length - 1]])).toBe("always()");
        // The steps that start Chrome keep its files in the folder the runner empties.
        for (const at of [order[2], order[3]]) expect(stepEnv(all()[at], "TMPDIR")).toBe("${{ runner.temp }}");
    });

    test("the files its first proof names are ones the image closes, and the live suite's own stack plants the endpoint's too", () => {
        const closed = stepEnv(all()[place("test_exec_user_llm_endpoint.py")], "CURIO_LIVE_CLOSED");
        const files = (closed ?? "").replace(/^"|"$/g, "").split(":");
        expect(files.length).toBeGreaterThan(3);
        for (const file of files) {
            expect(file).toMatch(/^\/app\//);
            expect([file, fs.existsSync(path.join(REPO_ROOT, file.slice("/app/".length)))]).toEqual([file, true]);
        }
        expect(read(IMAGE)).toContain("chmod -R go= docs/examples/prompts docs/examples/dataflows scripts utk_curio/backend/tests");
        expect(read(IMAGE)).toContain("find docs/examples -maxdepth 1 -type f -exec chmod go= {} +");
        expect(read("docker/docker-compose.ci-exec-user.yml")).toContain("    secrets:\n      - curio_llm_endpoint\n");
        expect(read(BUILD)).toMatch(/install -m 600 \/dev\/null ci-planted-llm-endpoint\n/);
    });

    test("its image holds all of the checkout the CI image does, and starts as a hosted one with no example in it", () => {
        const sources = [...read(IMAGE).matchAll(/^COPY (.+) \S+$/gm)].flatMap((match) => match[1].split(" "));
        // What the CI image copies to install the Python and Node packages with, which stay main's.
        const packages = ["package.json", "package-lock.json", "requirements.txt", "scripts/ci-requirements.txt"];
        const wanted = copiedIntoTheImage().filter((source) => !packages.includes(source) && !source.startsWith("utk_curio/frontend/"));
        expect(wanted.filter((source) => !sources.includes(source))).toEqual([]);
        const stack = services(STACK).get("curio") ?? [];
        const start = scalars(stack, "entrypoint");
        expect(start.slice(0, 5)).toEqual(["python", "curio.py", "start", "all", "--deploy"]);
        expect(start).not.toContain("--with-examples");
        expect(start).not.toContain("--testing");
        expect(start[start.indexOf("--solve-max-attempts") + 1]).toBe("10");
        expect(stack).toContain("      - CURIO_ISOLATION=fork");
        // The sandbox's token is one the start makes, which no file and no log holds.
        expect(`${read(STACK)}${jobLines("builds").join("\n")}`).not.toContain("CURIO_SANDBOX_TOKEN");
    });

    test("the page's code its servers run in Node is the checkout's, and answers as it is built", () => {
        const frontend = "utk_curio/frontend/urban-workflows";
        const [stage, image] = read(IMAGE).split(/^FROM \$\{MAIN\}\n/m);
        expect(stage).toMatch(/^FROM \$\{MAIN\} AS page_code$/m);
        for (const source of ["webpack.autk-data.config.js", "src/", "vendor/"]) {
            expect(stage).toContain(`\nCOPY ${frontend}/${source} `);
        }
        expect(JSON.parse(read(`${frontend}/package.json`)).scripts["build:autk-data"]).toContain("webpack.autk-data.config.js");
        // It is asked a mode its entry knows, which main's would take for a document to compile.
        const mode = /^RUN npm run build:autk-data [\s\S]*\| node dist\/autk-data-compile\.cjs (\w+) \| grep /m.exec(stage)?.[1];
        expect(read(`${frontend}/src/adapters/node/autkDataCompileServer.ts`)).toContain(`process.argv[2] === '${mode}'`);
        // Its bundle goes over the folder the checkout's own code went in.
        const copies = [...image.matchAll(/^COPY (.+)$/gm)].map((match) => match[1]);
        const placed = copies.indexOf(`--from=page_code /src/dist/autk-data-compile.cjs ${frontend}/dist/`);
        expect(placed).toBeGreaterThan(copies.indexOf("utk_curio/ utk_curio/"));
        expect(copies).toContain("utk_curio/ utk_curio/");
    });

    test("its ports, its project and its runs' place in the queue are no other job's", () => {
        const own = jobLines("builds").join("\n");
        const ports = ["CURIO_E2E_BACKEND_PORT", "CURIO_E2E_FRONTEND_PORT"].map((name) => new RegExp(`^ {6}${name}: "(\\d+)"$`, "m").exec(own)?.[1]);
        const others = `${read(BUILD)}\n${read(DEPLOY)}\n${fs.readdirSync(path.join(REPO_ROOT, "docker"))
            .filter((name) => name.endsWith(".yml") && !STACK.endsWith(name)).map((name) => read(`docker/${name}`)).join("\n")}`;
        for (const port of ports) {
            expect(port).toMatch(/^\d{4}$/);
            expect(others).not.toMatch(new RegExp(`\\b${port}\\b`));
        }
        // Published on the runner's loopback alone, and the sandbox's not at all.
        const published = (services(STACK).get("curio") ?? []).filter((line) => /:\d+"$/.test(line)).map((line) => line.trim());
        expect(published.map((line) => line.replace(/\{.*\}/, "{}"))).toEqual(['- "127.0.0.1:${}:5002"', '- "127.0.0.1:${}:8080"']);
        expect(text.match(/PROJECT: curio-ci-evals-builds$/gm)).toHaveLength(1);
        expect(text.match(/group: skill-evals-builds$/gm)).toHaveLength(1);
        expect(own).not.toMatch(/searxng|CURIO_SEARCH_URL/);
    });
});
