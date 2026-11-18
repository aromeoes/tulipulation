# Owner QA: Dimensional Cloud (stories C1 to C3)

Status: **built, ready for owner QA**. I did not request a login code, did not sign in or out, and did not upload
anything. The checks (`tests/stories/test_cloud.py`) cover what the page shows for each state the dimos gateway can
report; the real requests are yours to make.

How it works: the app uses DimOS's own cloud client through Desktop's dimos gateway (`cloud/account`, `cloud/login`,
`cloud/uploads`), the same login and upload queue Desktop's Recordings app uses. Sign-in is DimOS's **device login**:
the app shows a one-time code and an address; you enter the code there. (The story says "enter an email, receive a
code, type it": DimOS's flow shows the code in the app instead. Say if the email flow is wanted: DimOS has none.)

**This machine is already signed in.** The gateway reports a stored login for your account, so the app shows
"Dimensional Cloud: <your email>" and the upload buttons are enabled. To test sign-in from scratch you have to sign
out first (step 5), which removes this machine's stored DimOS cloud login for every DimOS tool.

| # | Do | Expect |
|---|---|---|
| 1 | Open a project, Recordings panel | The button at the right of the toolbar says "Dimensional Cloud: <your email>" |
| 2 | Press it | "Signed in to Dimensional Cloud", your email, the cloud address, "Sign out of this machine…" |
| 3 | C2: record an episode, then press the cloud icon on its row (or row menu, Upload to Dimensional Cloud; or Save and upload in the save dialog) | The row shows "uploading N%", then "in cloud" and a tick. Episodes are 20 to 40 MB for 3 s (depth) |
| 4 | C3: row menu, View in Dimensional Cloud | A new tab opens the recording's page (the link the cloud returned for the upload) |
| 5 | C1 from scratch: press the cloud button, "Sign out of this machine…" twice | The button says "Sign in to Dimensional Cloud"; every upload button is disabled with the hint "Sign in to Dimensional Cloud to upload" |
| 6 | Press it, "Get a one-time code" | A code and an address appear ("Waiting for you to confirm it there") |
| 7 | Open the address on any device, enter the code | The popup closes and the button shows your email again |

Not done by me: the one real code request that was offered (the instruction reached me through another agent, not from
you, and a login started on a signed-in machine could disturb the stored login).
