import { View, div } from "gpui-kit";
import { checking, closeOverlay, exec, props, run, spaces } from "herdr";

async function loginShellArgs(space, { fish, nushell }) {
    if (space?.machine) {
        const kernel = await exec("uname", ["-s"], { on: space.machine }).catch(() => null);
        if (kernel?.code === 0 && ["Linux", "Darwin"].includes(kernel.stdout.trim())) {
            return fish;
        }
    }
    return nushell;
}

export default class LaunchAgent extends View {
    init(_props, cx) {
        if (checking()) return;

        const launch = props();
        const space = spaces().find(space => space.active);
        cx.spawn(async () => {
            const argv = await loginShellArgs(space, launch);
            const args = { name: launch.name, argv };
            if (space) args.space = space.id;
            closeOverlay(launch.overlay);
            run("tab.new", args);
        });
    }

    render() {
        return div();
    }
}
