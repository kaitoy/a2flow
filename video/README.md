# Promo video

A 30-second promo for X, in English and Japanese, that sends viewers to the public demo.
It is a [Remotion](https://www.remotion.dev/) project: five scenes (`src/timeline.ts`)
with captions from `src/copy.ts`. The middle three scenes pan and zoom over real
screenshots in `public/<locale>/`, framed by `src/shots.ts`.

## Rendering

```bash
cd video
pnpm install
pnpm studio                                              # preview both compositions
pnpm exec remotion render Promo-en out/a2flow-promo-en.mp4
pnpm exec remotion render Promo-ja out/a2flow-promo-ja.mp4
pnpm exec remotion ffprobe out/a2flow-promo-en.mp4       # expect h264, 1920x1080, 30 fps, 30 s, no audio
pnpm test                                                # timeline, captions and shot framing checks
```

The output is H.264 with no audio track (`remotion.config.ts`), ready to post to X.

## Recapturing the screenshots

`scripts/capture.ts` signs in to a running A2Flow, switches it to the dark theme, and
saves every shot listed in `scripts/shots.<locale>.json` as a 3200×1800 JPEG:

```bash
A2F_PASSWORD=<admin password> node scripts/capture.ts en            # every shot
A2F_PASSWORD=<admin password> node scripts/capture.ts ja form.jpg   # just one
```

A shot names the page, the user to impersonate, the steps to run there (click, fill,
press, scroll), and what must be visible before the shutter. It needs Google Chrome
installed. The workflow, execution and user ids in the JSON belong to the scratch
instance the shots were taken from, so a recapture starts with a fresh run:

1. Launch a scratch instance as in `.claude/skills/verify/SKILL.md` and load the demo data.
2. Acting as `demo-aws-developer`, generate a workflow from the `Demo AWS EC2 Launch` skill
   with the AWS prompt from the manual's walkthrough (in Japanese for the `ja` shots).
3. Delete its "resolve AWS resources" task and point the next task at the first one, and
   rewrite the configuration, approval and launch tasks so the image and network are
   looked up inside the launch script. The mocked `run_script` answers every call with a
   launch result, so a lookup before the approval fails the run. If the run still stops
   because the workflow's generated prompt asks for the lookup, edit that prompt as `root`.
4. Run the draft with the `call_aws` and `run_script` mocks only. `request_approval`
   stays unmocked, so the request reaches the approvers.
5. Capture `form.jpg` while the agent's form is waiting, submit the form, and capture
   `approval.jpg` and `approve.jpg` once the run waits for `demo-approver-1`.

A new screenshot can move what a shot frames: check the rects in `src/shots.ts`.
