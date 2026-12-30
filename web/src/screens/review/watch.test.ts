import { Watch } from "./watch";

// The time that a question has stood before the owner, on clocks that the test moves.

const stored = () => {
  const values = new Map<string, string>();
  return { getItem: (name: string) => values.get(name) ?? null, setItem: (name: string, value: string) => void values.set(name, value) } as unknown as Storage;
};
function clocks() {
  const now = { wall: 1_790_000_000_000, page: 5_000 };
  return { now, pass: (sec: number) => ((now.wall += sec * 1000), (now.page += sec * 1000)), of: { wall: () => now.wall, page: () => now.page } };
}
const one = { id: 12, mark: "a".repeat(12) };

describe("the seconds of an answer", () => {
  it("count from the first look, whole, and no further than 300", () => {
    const time = clocks();
    const watch = new Watch(stored, time.of);
    watch.look(one);
    time.pass(34.9);
    watch.look(one);
    expect(watch.seconds(one)).toBe(34);
    time.pass(10_000); // the computer slept, or the window stood behind another one
    expect(watch.seconds(one)).toBe(300);
    expect(watch.seconds({ id: 13, mark: "b" })).toBe(0);
  });
  it("go on after a reload, and an owner who loads the page again wins no new first look", () => {
    const [time, storage] = [clocks(), stored()];
    new Watch(() => storage, time.of).look(one);
    time.pass(20);
    const again = new Watch(() => storage, { ...time.of, page: () => time.now.page - 5_020 - 1_790_000 });
    again.look(one);
    expect(again.seconds(one)).toBe(20);
  });
  it("do not follow a clock that jumps while the page is open, and stay between 0 and 300 when it jumped before", () => {
    const [time, storage] = [clocks(), stored()];
    const watch = new Watch(() => storage, time.of);
    watch.look(one);
    time.now.wall -= 86_400_000;
    time.now.page += 7_000;
    expect(watch.seconds(one)).toBe(7);
    expect(new Watch(() => storage, time.of).seconds(one)).toBe(0);
    time.now.wall += 2 * 86_400_000;
    expect(new Watch(() => storage, time.of).seconds(one)).toBe(300);
  });
  it("are left out when the proposal was seen, also in another window and after a reload", () => {
    const [time, storage] = [clocks(), stored()];
    const [here, there] = [new Watch(() => storage, time.of), new Watch(() => storage, time.of)];
    here.look(one);
    there.see(one);
    expect([here.seconds(one), here.saw(one), new Watch(() => storage, time.of).seconds(one)]).toEqual([null, true, null]);
  });
  it("a question that reads another way hides its proposal again, starts a new time, and gives no seconds to who knew the old one", () => {
    const time = clocks();
    const storage = stored();
    const watch = new Watch(() => storage, time.of);
    const changed = { ...one, mark: "b".repeat(12) };
    watch.look(one);
    time.pass(50);
    expect(watch.seconds(changed)).toBe(0);
    watch.see(changed);
    const third = { ...one, mark: "c".repeat(12) };
    expect([watch.saw(third), watch.seconds(third)]).toEqual([false, null]);
  });
  it("count in a browser that keeps nothing, and pass over what is not theirs", () => {
    const time = clocks();
    const forbidden = new Watch(() => {
      throw new DOMException("no", "SecurityError");
    }, time.of);
    forbidden.look(one);
    time.pass(3);
    expect(forbidden.seconds(one)).toBe(3);
    forbidden.see(one);
    expect(forbidden.saw(one)).toBe(true);
    const storage = stored();
    for (const text of ["{", "null", '[1,{"id":12}]', '{"a":1}']) {
      storage.setItem("fsh-answers-watch", text);
      expect(new Watch(() => storage, time.of).seconds(one)).toBe(0);
    }
  });
  it("of a card is another one than of a question with the same number", () => {
    const [time, storage] = [clocks(), stored()];
    const [people, cards] = [new Watch(() => storage, time.of), new Watch(() => storage, time.of, "sample")];
    people.see(one);
    time.pass(5);
    cards.look(one);
    time.pass(7);
    expect([cards.saw(one), cards.seconds(one), people.seconds(one)]).toEqual([false, 7, null]);
    expect(new Watch(() => storage, time.of, "sample").seconds(one)).toBe(7);
  });
});
