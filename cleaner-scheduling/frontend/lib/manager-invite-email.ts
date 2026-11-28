const subject = "Your Lucena Systems workspace invitation";
const introduction = "You’ve been invited to join a company workspace on Lucena Systems.";
const access = "Use one sign-in for Cleaner, Guest Messages, and Maintenance.";
const instructions = "Use the email address that received this invitation. Your link expires 24 hours after it was created.";

export function managerInviteEmail(recipient: string, link: string) {
  const text = [introduction, access, `Accept invitation: ${link}`, instructions].join("\n\n");
  const address = encodeURIComponent(recipient).replace("%40", "@");
  return {text, mailto: `mailto:${address}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(text.replaceAll("\n", "\r\n"))}`};
}
