/**
 * The node system: every kind of node Curio has, with what a package's node
 * needs of the page (`index.ts`), and the registry they are found in. The
 * canvas's and the dashboard's parts of the app start with it, and no other
 * page loads it.
 *
 * It fetches the installed packages as it arrives, so the palette is filled
 * before anything reads it. With no sign-in the refresh asks for nothing, and
 * the sign-in refreshes the registry itself (`UserProvider`).
 */
import './index';
import './packagesClient';
import { refreshPackageRegistry } from './packageRegistryBootstrap';

void refreshPackageRegistry();
