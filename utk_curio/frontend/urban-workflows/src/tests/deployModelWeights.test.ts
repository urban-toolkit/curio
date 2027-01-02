/**
 * The weights a model package's fetch names are in neither git, the image
 * nor the pip package. The server downloads those of the examples' models
 * once a start with --with-examples is up, and any other model's the first
 * time a node runs it, into a folder that outlives the container, which
 * isolated node code reads in place: docker-compose.deploy.yml mounts
 * ./model-weights at /model-weights and names it, and each stack of the
 * Deploy workflow mounts the one folder both share instead and passes
 * --model-weights-dir /model-weights itself, for a release whose launcher
 * reads it. The server writes the folder, so it is mounted writable, and it
 * is root's, the account the container's server runs as: every account reads
 * it and no other writes it.
 */
import { read } from "./_support/workflowPaths";

describe("The deploy's fetched model weights", () => {
    const workflow = read(".github/workflows/deploy.yml");

    test("each stack mounts the shared folder for the server to write and names it, for a release that reads it", () => {
        expect(workflow.match(/grep -q -e '"--model-weights-dir"' utk_curio\/main\.py/g)).toHaveLength(2);
        expect(workflow.match(/weights_args=', "--model-weights-dir", "\/model-weights"'/g)).toHaveLength(2);
        // Curio's volumes in the site file: the weights folder first, when
        // the release reads it, then the bucket mounts' bind.
        expect(
            workflow.match(
                /^( +)if \[ -n "\$weights_args" \]; then\n\1 {2}curio_volumes='"\/srv\/curio-model-weights:\/model-weights"'\n\1fi$/gm,
            ),
        ).toHaveLength(2);
        expect(
            workflow.match(/printf ' {4}volumes: \[%s\]\\n' "\$curio_volumes" >> "\$site"/g),
        ).toHaveLength(2);
        expect(workflow).not.toMatch(/model-weights:ro/);
        // Before the top-level secrets the site file may end with.
        for (const job of workflow.split(/^ {2}deploy-(?:dev|stable):$/m).slice(1)) {
            expect(job.indexOf("volumes: [")).toBeGreaterThan(-1);
            expect(job.indexOf("secrets: [%s]")).toBeGreaterThan(-1);
            expect(job.indexOf("volumes: [")).toBeLessThan(job.indexOf("secrets: [%s]"));
            expect(job.indexOf("curio_volumes='")).toBeGreaterThan(-1);
            expect(job.indexOf("curio_volumes='")).toBeLessThan(job.indexOf("volumes: ["));
        }
    });

    test("each stack gives the folder to root, readable by every account and writable by no other", () => {
        const owned =
            'docker run --rm --pull=never -v /srv/curio-model-weights:/weights "$curio_image" sh -c ' +
            "'chown -R 0:0 /weights && chmod -R u+rwX,go+rX,go-w /weights' < /dev/null";
        expect(workflow.split(owned)).toHaveLength(3);
        // In the image the stack's build just made, never pulled
        // (rootStepsNeverPull.test.ts), for a release that reads the folder,
        // and before the stack starts with the folder mounted.
        for (const job of workflow.split(/^ {2}deploy-(?:dev|stable):$/m).slice(1)) {
            const at = job.indexOf(owned);
            const built = job.indexOf(" build --no-cache\n");
            expect([at > -1, built > -1]).toEqual([true, true]);
            expect(at).toBeGreaterThan(built);
            expect(at).toBeLessThan(job.indexOf(" up -d --force-recreate --remove-orphans\n"));
            expect(job.slice(0, at)).toMatch(/\n( +)if \[ -n "\$weights_args" \]; then\n\1 {2}$/);
        }
    });

    test("the deploy overlay mounts a folder of the checkout there, for the server to write", () => {
        const overlay = read("docker/docker-compose.deploy.yml");
        // From docker/, where Compose resolves the overlay's paths: the checkout's model-weights/.
        expect(overlay).toMatch(/^ {6}- \.\.\/model-weights:\/model-weights$/m);
        expect(overlay).not.toMatch(/model-weights:ro/);
    });

    test("a start with the examples downloads their models into a folder that outlives the container", () => {
        const overlay = read("docker/docker-compose.deploy.yml");
        expect(overlay).toMatch(/^ {6}- --with-examples$/m);
        expect(overlay).toMatch(/^ {6}- --model-weights-dir\n {6}- \/model-weights$/m);
        // The image's own start, as docker-compose.yml runs it: into .curio, which that file mounts.
        const start: string[] = JSON.parse(/^CMD (\[.*\])$/m.exec(read("docker/Dockerfile"))?.[1] ?? "[]");
        expect(start).toContain("--with-examples");
        expect(start[start.indexOf("--model-weights-dir") + 1]).toBe("/app/.curio/model-weights");
        expect(read("docker/docker-compose.yml")).toMatch(/^ {6}- \.\.\/\.curio:\/app\/\.curio(?: |$)/m);
    });

    test("the weights are in neither git nor the image", () => {
        const gitignore = read(".gitignore");
        expect(gitignore).toMatch(/^\/packages\/\*\/models\/\*\/$/m);
        expect(gitignore).toMatch(/^\/model-weights\/$/m);
        const dockerignore = read("docker/Dockerfile.dockerignore");
        expect(dockerignore).toMatch(/^packages\/\*\/models\/\*\/\*\*$/m);
        expect(dockerignore).toMatch(/^model-weights$/m);
    });
});
