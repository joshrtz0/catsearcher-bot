# Cat alert

Posts to Discord when a new cat is listed at Annenberg PetSpace or Rory To The Rescue.

- **Timing:** each run checks both shelters, waits 15 minutes, then starts the next run. It does not depend on GitHub's scheduler, which only acts as an hourly backup.
- **The wait:** set by the `wait-15-min` environment (Settings > Environments). It only works while this repo is public. Do not remove its wait timer, or runs will start back to back.
- **Discord link:** stored as the Actions secret `DISCORD_WEBHOOK_URL`. Never put it in a file.
- **Ping:** new cats ping `@everyone`. Change `DISCORD_MENTION` in the workflow file to change that.
- **Start or restart:** Actions > Cat alert > Run workflow. Tick the box to post photos of every available cat.
- **Stop:** Actions > Cat alert > ... > Disable workflow.
- Rory cats marked "(Pre Adopt)" are skipped until that tag is removed.
- If a shelter's list can't be read 6 times in a row, the bot says so in Discord.
