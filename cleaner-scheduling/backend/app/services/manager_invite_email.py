from html import escape

SUBJECT = "Your Lucena Systems workspace invitation"
INTRODUCTION = "You’ve been invited to join a company workspace on Lucena Systems."
ACCESS = "Use one sign-in for Cleaner, Guest Messages, and Maintenance."
INSTRUCTIONS = "Use the email address that received this invitation. Your link expires 24 hours after it was created."


def manager_invite_email(link: str) -> tuple[str, str]:
    plain = "\n\n".join((INTRODUCTION, ACCESS, f"Accept invitation: {link}", INSTRUCTIONS))
    html = f"""
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="#f7f6f2"
  style="font-family:Arial,sans-serif;color:#253122">
  <tr><td align="center" style="padding:16px">
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px">
      <tr><td bgcolor="#253122" style="padding:18px 24px;color:#ffffff;font-size:17px;font-weight:bold">
        Lucena Systems
      </td></tr>
      <tr><td bgcolor="#ffffff" style="padding:24px;line-height:1.5">
        <h1 style="margin:0 0 14px;font-size:26px;line-height:1.2">You’re invited</h1>
        <p style="margin:0 0 12px">{INTRODUCTION}</p>
        <p style="margin:0 0 22px">{ACCESS}</p>
        <p style="margin:0 0 22px"><a href="{escape(link)}"
          style="display:inline-block;padding:12px 20px;background-color:#253122;border-radius:6px;
                 color:#ffffff;font-weight:bold;text-decoration:underline">Accept invitation</a></p>
        <p style="margin:0;color:#555e53;font-size:14px">{INSTRUCTIONS}</p>
      </td></tr>
    </table>
  </td></tr>
</table>"""
    return plain, html
