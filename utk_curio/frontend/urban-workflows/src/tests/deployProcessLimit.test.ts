/**
 * The deployed stack holds at most 32768 processes and threads in all
 * (docker-compose.deploy.yml's pids_limit), behind the count each account's
 * node code keeps to (RLIMIT_NPROC, which counts each account's own) and the
 * count a zygote's runs keep to together, so the accounts' runs together stay
 * bounded whatever their number, as the CI overlays bound theirs.
 */
import { services, value } from "./_support/composeFile";

test("the deploy overlay holds the curio service to 32768 processes", () => {
    const curio = services("docker/docker-compose.deploy.yml").get("curio");
    expect(curio).toBeDefined();
    expect(value(curio as string[], "pids_limit")).toBe("32768");
});
