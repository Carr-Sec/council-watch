# Council Watch

**Get an alert when your city or county puts surveillance tech on a meeting agenda.**

License plate cameras, facial recognition, police drones, gunshot sensors and camera networks usually get approved at ordinary council meetings, often as one line in a consent agenda posted a few days ahead. Most people find out after the vote.

Council Watch checks your local agendas every day and opens a GitHub Issue when something matches. GitHub emails you the issue, so you hear about it in time to read the item, comment, or show up.

It's free and runs on GitHub's servers. You don't need to run anything on your computer.

## What an alert looks like

> **[Springfield, IL] License plate readers on the 2027-01-14 2:00 PM agenda**
>
> **Springfield, IL**: Public Safety Committee (2027-01-14 2:00 PM)
> Item: Found inside the agenda PDF
>
> **License plate readers**: Matched: Flock Safety, license plate reader
> > Consent Agenda Item 7. Approve contract renewal with Flock Safety for additional license plate reader cameras on Main St. $214,000
>
> Cameras that log every passing car's plate, time and location...
>
> Links: meeting page, agenda PDF, file number

## Set it up (about 5 minutes)

1. **Fork this repo**: the **Fork** button at the top right.
2. **Turn on Issues**: in your fork, go to **Settings → General → Features** and check **Issues**. Forks have them off by default.
3. **Turn on Actions**: open the **Actions** tab and click **I understand my workflows, go ahead and enable them**.
4. **Add your city**: edit `config.yml` (the pencil icon on GitHub works fine):
   ```yaml
   places:
     - name: Denver, CO
       legistar: denver
   ```
   **Finding the name:** open your council's meeting calendar. If the address looks like `https://SOMETHING.legistar.com`, use `SOMETHING`. Hundreds of US cities and counties use Legistar.
   **Not on Legistar?** Use the page that lists your agendas instead:
   ```yaml
     - name: My Town
       agenda_page: https://www.mytown.gov/agendas
   ```
5. **Watch the repo for alerts**: click **Watch → Custom → Issues** so GitHub emails you.
6. **Test it**: **Actions → Council Watch → Run workflow**. After that it runs every morning on its own.

## What it looks for

Defined in `keywords.yml`, grouped so each alert explains what the tech does:

- License plate readers (ALPR, Flock Safety, Vigilant...)
- Facial recognition and biometrics
- Drones, including "drone as first responder" programs
- Gunshot and audio sensors (ShotSpotter / SoundThinking)
- Real time crime centers and camera networks (Fusus, Ring Neighbors...)
- Phone and data surveillance (cell site simulators, Cellebrite, location data brokers...)
- Predictive policing and data platforms (Palantir...)
- Surveillance policy votes (oversight ordinances, data-sharing agreements)

Add your own words with `extra_keywords`, and drop noisy ones with `ignore_keywords`, both in `config.yml`.

## Good to know

- It matches by keyword, so some alerts will be harmless (a contract renewal, or "drone" in a mosquito spraying item). Read the item before acting.
- It reads agenda item titles, and also the agenda PDF where a city posts one, which catches items buried in consent agendas.
- Some cities lock their Legistar data behind a token (New York City, for example). Put the token in a repo secret and add `token_env: YOUR_SECRET_NAME` under that place.
- `seen.json` remembers what was already reported, so you never get the same alert twice.
- Legistar's firewall sometimes refuses requests from GitHub's servers for a day. Council Watch waits and retries, and if a city still won't load it skips that day with a warning instead of failing. You only get a failure email if nothing has loaded for 3 days in a row, or if a city name in `config.yml` is wrong.

## Run it on your computer

```bash
pip install -r requirements.txt
python watch.py --dry-run     # prints alerts instead of opening issues
```

## Ideas to build on

Send alerts to Discord, Slack or email directly. Add a map of which cities near you have approved what. Track how council members voted. Watch school board agendas for student-monitoring software. Pull requests are welcome.

## License

MIT. Made by [Carr.Sec](https://carrsec.pages.dev). Meeting data comes from each city's public records through the Legistar Web API.
