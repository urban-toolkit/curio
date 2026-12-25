import React from "react";
import clsx from "clsx";

import { useHostedGuest } from "../../apiSettings/useHostedGuest";
import styles from "./UpMenu.module.css";

/**
 * The message at the top middle of one of Curio's dataflows, with the button
 * that keeps a change: nobody changes the dataflow itself. An account, and a
 * local user with no sign-in, copies it. A hosted guest has no account to copy
 * it to: what it changes is kept for the visit, and comes along to the account
 * it creates.
 */
export function CuriosMessage({ copying, onCopy, onCreateAccount }: {
    /** Whether a copy is being made: the button waits for it. */
    copying: boolean;
    onCopy: () => void;
    onCreateAccount: () => void;
}) {
    const hostedGuest = useHostedGuest();
    return (
        <div className={clsx(styles.sharedBanner, styles.curiosMessage)} role="status" data-testid="curios-message">
            <span>
                {hostedGuest
                    ? "This is Curio's dataflow. Create an account and copy it to keep your changes."
                    : "This is Curio's dataflow. Copy it to your account to keep your changes."}
            </span>
            <button
                type="button"
                className={styles.curiosMessageButton}
                disabled={copying}
                onClick={hostedGuest ? onCreateAccount : onCopy}
            >
                {hostedGuest ? "Create an account" : "Copy to my account"}
            </button>
        </div>
    );
}
