import { useEffect, useRef } from 'react';

/** Runs `run` once, when the component is on screen: the only place that holds a mount effect, so the rest of the
 * interface never starts a read, a timer or a subscription while React renders. A render React sets aside (a lazy
 * section still loading under `Suspense`) never mounts, so it asks nothing and leaves nothing running. `run` may
 * return what stops its work (a timer, a subscription); it is called when the component leaves the screen. */
export function useMountEffect(run: () => void | (() => void)) {
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(run, []);
}

/** Runs `run` once, the first time `ready` is true once the component is on screen (what is read depends on something
 * that is known only later, such as the modules or a list that was empty). Never during a render. */
export function useOnceWhen(ready: boolean, run: () => void) {
  const done = useRef(false);
  useEffect(() => {
    if (!ready || done.current) return;
    done.current = true;
    run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready]);
}

/** Runs `run` when the component is on screen and again each time `key` changes (a read that depends on what is
 * shown: a vault, an event, a mode). `isCurrent()` is false once `key` changed or the component left, so a late
 * answer is dropped instead of updating a screen that no longer asks for it. Never during a render. */
export function useKeyedEffect(key: string | boolean, run: (isCurrent: () => boolean) => void) {
  useEffect(() => {
    let live = true;
    run(() => live);
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
}
