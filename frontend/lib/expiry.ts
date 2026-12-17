/** Set when the server rejects a session, read once by the sign-in page: several redirects can race, and the reason
 *  must survive whichever one wins. */
export const EXPIRED_NOTE = "neuromas_session_expired";
