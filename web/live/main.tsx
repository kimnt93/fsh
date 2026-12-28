import { start } from "../src/app/start";
import { Door, type Fetch } from "./door";
import { Live } from "./Live";

// The product: the page that `fsh dashboard` serves.

const ask: Fetch = (path, init) => window.fetch(path, init);
const door = new Door({ fetch: ask, storage: () => window.localStorage, location: window.location, history: window.history });
door.enter();
start(<Live door={door} fetch={ask} />);
