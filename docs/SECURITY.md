# Security

Orbit runs programs it did not write and reads text it did not choose. This is what stands in the way,
and where it stops.

## What Orbit keeps to

- **Orbit holds no service key.** Fly connectors hold them. The live Sprite has no Fly token either.
- **Nothing risky runs next to your things.** Programs run in a sealed copy with no internet, no
  connectors, fake keys and none of your files, except the ones the job is about.
- **A copy must prove its seal** with real requests to the internet, name lookup, the Sprites API and the
  connector gateway. If it cannot, it is not used.
- **Writes wait for your Yes.** What is written is exactly what you were shown. A new file in Box, a pull
  request on GitHub and a new skill all wait.
- **There is no code to** merge, delete or share on Box or GitHub, or to send mail.
- **Outside text is information.** Words in a page, a file, a picture or memory never choose an action.
- **Things that look like a key** are not remembered, written out or acted on.

## Who can do what

| | Visitor | Owner |
| --- | --- | --- |
| Watch the replay | Yes | Yes |
| Start jobs | A few small ones a day | Yes |
| See a visitor's or owner's jobs and memory | Only their own | Only their own |
| Box, GitHub, voice, circling, past chats | No | Yes |
| Change settings, forget memory, approve | No | Yes |

The owner key is sent once and becomes a cookie that scripts cannot read. It is never part of an
address. Request size, request rate and sign-in attempts are limited in `orbit.toml`.

## Limits you should know

- The watcher reports what a program did **in one run**. A program can notice it is watched and behave.
- A clean PDF check means none of the known tricks were found. It does not prove the file is safe.
- Finding secrets works by pattern, so it can miss one.
- The Box and GitHub sign-ins can do more than Orbit does. The limit is in Orbit's code, not in the sign-in.
- Your words, circled pictures and file summaries go to the AI company, and voice goes to Deepgram.
  Their terms apply. Free tiers may use what you send.
- While Orbit runs on your own computer, other programs there can reach its connectors.
- A passing result is only as good as the contract, so read the rules Orbit says it chose.

## Found a problem?

Please report it privately with **Report a vulnerability** on the repository's Security tab, if it is
shown there. If not, open an issue that says only that you found one, without the details.
