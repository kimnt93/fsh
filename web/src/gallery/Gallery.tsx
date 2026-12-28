import { useState } from "react";
import design from "../../design.json";
import { Screen, Text } from "../primitives";
import css from "./gallery.module.css";
import { gallery } from "./states";

// /gallery: every screen in every state of design.json side by side, at a width you pick.
// /gallery/<screen>/<state>: one state alone, full size; the screenshots are taken from these.

type Width = keyof typeof design.widths;

const widths = Object.keys(design.widths) as Width[];

export function GalleryIndex() {
  const [width, setWidth] = useState<Width>("mobile");
  const size = design.widths[width];
  return (
    <main className={css.page}>
      <h1 className={css.title}>Gallery</h1>
      <p className={css.lead}>
        Every screen in every state, at the width you pick. Open a state alone to see it full size,
        or try it in the clickable prototype.
      </p>
      <div className={css.widths} role="group" aria-label="Width">
        {widths.map((name) => (
          <button
            key={name}
            type="button"
            className={css.width}
            aria-pressed={name === width}
            onClick={() => setWidth(name)}
          >
            {`${name}, ${design.widths[name].width} px`}
          </button>
        ))}
      </div>
      {Object.entries(design.screens).map(([screen, spec]) => (
        <section key={screen} className={css.screen} aria-labelledby={`screen-${screen}`}>
          <h2 id={`screen-${screen}`} className={css.screenTitle}>
            {spec.title} <span className={css.name}>{screen}</span>
          </h2>
          <ul className={css.states}>
            {Object.entries(spec.states).map(([state, description]) => {
              const entry = gallery[screen]?.[state];
              return (
                <li key={state} className={css.state}>
                  <h3 className={css.stateTitle}>{state}</h3>
                  <p className={css.description}>{description}</p>
                  {entry ? (
                    <>
                      <div className={css.frame}>
                        <iframe
                          title={`${spec.title}, ${state}, ${width}`}
                          src={`/gallery/${screen}/${state}`}
                          width={size.width}
                          height={Math.min(size.height, 640)}
                          loading="lazy"
                        />
                      </div>
                      <p className={css.links}>
                        <a href={`/gallery/${screen}/${state}`}>Open alone</a>
                        <a href={entry.prototype}>Try it in the prototype</a>
                      </p>
                    </>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </main>
  );
}

export function GalleryState({ screen, state }: { screen: string; state: string }) {
  const entry = gallery[screen]?.[state];
  if (!entry) {
    return (
      <Screen title="No such state">
        <Text>{`design.json has no state "${state}" for the screen "${screen}".`}</Text>
      </Screen>
    );
  }
  return entry.render();
}
