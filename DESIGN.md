# DESIGN

> Draft. Rewrite it in your own words before committing. The interview will ask about it.

## Audience

My family: Mom (the person the film is for), Dad (my partner in the surprise), my sister (abroad, back on Sunday), and close relatives in our family group chat.

## Where they will watch

On phones, forwarded in the family group chat. That makes the **vertical 9:16 export the main version**, with short shots and subtitles readable on a small screen.

## What they should feel at the end

- **Mom:** loved, and delighted to relive the moment she opened the door.
- **My sister:** included, even though she missed that night. That's why the ending turns back to Sunday.
- **Everyone:** they should smile at the "Okay, Mom" moment, because they know what's coming.

## Logline

Mom agrees to celebrate her birthday on Sunday when everyone is home, not knowing her child and husband have planned a surprise for that very night.

## Structure and why

| Act          | Shots   | Purpose                                              |
| ------------ | ------- | ---------------------------------------------------- |
| Distance     | s01–s02 | I'm far away, so the call is all I have              |
| The plan     | s03–s05 | Mom's own plan sets the expectation: wait for Sunday |
| The secret   | s06–s08 | The "okay" hides a conspiracy with Dad               |
| The surprise | s09–s11 | Distance crossed, door opens, Sunday still to come   |

Every shot's reason is in `storyboard.json` → `shots[].reason`.

## Design choices

- **Illustrated, not photoreal.** A warm, hand-painted style instead of real likenesses. It's more forgiving of AI face drift, and it keeps my family's real faces out of free endpoints.
- **One narrator voice.** Mom's and Dad's words are reported by the narrator, not spoken in synthetic copies of their voices.
- **Music in three moods:** warm (the call), playful pizzicato (the secret), swelling strings (the door).

## User test 1: radio cut (date/time: 2026-11-26, approx. 20:00–20:20 EAT / 17:00–17:20 UTC)

Sent `outputs/radio_cut.mp4` (82 s, narration only) separately to each person with two questions: *What did you feel at the end? What was confusing?* Answers are quoted as given.

| Who | Relation | What they said | What I changed |
| --- | -------- | -------------- | -------------- |
| Dad | Father (in the film) | **Felt:** "I felt happy and emotional. It reminded me that spending time together as a family is more important than the celebration itself. The surprise was a beautiful moment." **Confusing:** "At first, I thought the narrator was too far away to come home. I was a little confused about how they managed to arrive that same evening." | s01: "a city away" → "many hours away from home"; s09: "That evening, I went home." → "That evening, as soon as I left the office, I took the long bus ride home." (E-004) |
| Sister | Sister (mentioned, not shown) | **Felt:** "I felt touched. I especially liked that the narrator mentioned celebrating again on Sunday when everyone would be together. It made the story feel warm and inclusive." **Confusing:** "I wasn't sure whether the surprise was planned before the morning phone call or after their mother suggested celebrating on Sunday." | s07: "Dad and I had already decided." → "Right after that call, Dad and I made a plan from our offices." (E-004) |
| Cousin | Cousin (not in the film) | **Felt:** "I felt happy and nostalgic. It reminded me of our own family celebrations. I liked how an ordinary birthday became a special memory." **Confusing:** "The transition between hiding the cake and travelling home felt a little sudden. I would have liked a smoother transition." | s09 now bridges the cake (s08) and the journey: "as soon as I left the office… the long bus ride home", matching the bus keyframe (E-004) |

**Against the risks predicted before testing (ETHICS.md):** nobody mentioned pronunciation or the reported speech in s05–s06; Dad didn't correct any facts; and the empty-chair worry didn't land — my sister felt *included* by the Sunday ending. The confusion that did come up (timeline and distance) wasn't on that list.

## User test 2: first picture cut (date/time: TODO when sent)

**What's being tested:** `outputs/final/film_9x16.mp4` as built at 14:48 UTC: 82 s, all 11 illustrated keyframes with slow Ken Burns moves, English subtitles, the Amharic end card, and no music yet. It still has the **old** s01/s07/s09 narration, because the E-004 lines can't be voiced until the TTS quota resets. So this test is about the **pictures**; the timeline fix gets its own check (user test 3) once the new lines are voiced.

**Who:** the same three as test 1 (Dad, sister, cousin), so answers can be compared. Sent privately, one by one, as in test 1, to be watched on their phone.

**Message to send** (same words to each):

> Here's the film with pictures now (about 1.5 min, watch it on your phone with sound). The pictures are AI paintings, not photos. Four quick questions:
> 1. What did you feel at the end?
> 2. Was anything confusing?
> 3. Does anyone or anything look wrong, or not like us? (faces, ages, places)
> 4. Could you read the subtitles easily on your phone?

**What I'll look for** (predictions, to check against the answers): Mom looking older in s10 than in s03 (seen in the keyframes, EXPERIMENTS E-005); the s08 cake shot reading as odd (Dad crouching under the shelf); subtitles too small or too fast on short shots (s02 is 5 s).

| Who | Relation | What they said (quoted as given) | What I changed |
| --- | -------- | -------------------------------- | -------------- |
| Dad | Father (in the film) | TODO | |
| Sister | Sister (mentioned, not shown) | TODO | |
| Cousin | Cousin (not in the film) | TODO | |
