package spellbench.kit.core;

/** Interrupts the runner's world thread at a request's safety deadline (design 5.4 item 2d). */
public final class Watchdog {

    private final Thread thread;
    private boolean cancelled;
    private boolean fired;

    public Watchdog(Thread target, long ms) {
        thread = new Thread(() -> {
            try {
                Thread.sleep(ms);
            } catch (InterruptedException e) {
                return;
            }
            synchronized (this) {
                if (!cancelled) {
                    fired = true;
                    target.interrupt();
                }
            }
        }, "kit-watchdog");
        thread.setDaemon(true);
        thread.start();
    }

    public synchronized boolean fired() {
        return fired;
    }

    /** No interrupt arrives after this returns: one under way is waited for, so the caller can clear it. */
    public void cancel() {
        synchronized (this) {
            cancelled = true;
        }
        thread.interrupt();
    }
}
