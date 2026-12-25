/**
 * Privacy policy.
 *
 * Every factual sentence here describes code that exists, and the comment
 * beside it names where. That is the same rule as `about.tsx`: if one of these
 * mechanisms changes, this page becomes a false statement rather than a stale
 * one, so whoever changes the mechanism changes the sentence.
 *
 * What the code cannot know - who the controller is, where the servers are,
 * how long logs and contact messages are kept - is a `<Fill>` placeholder,
 * rendered loudly, and listed in COMPLIANCE_BUSINESS_INPUTS.md. The page is a
 * draft until those are filled and a lawyer has read it; the banner at the top
 * says so to anyone who lands here first.
 */

import { usePageMeta } from "@/lib/usePageMeta";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import {
  LEGAL_DRAFT_NOTE,
  LEGAL_H2,
  LEGAL_LIST,
  LEGAL_P,
  LEGAL_PAGE,
  LEGAL_PLACEHOLDER,
  LEGAL_TABLE,
  LEGAL_TD,
  LEGAL_TH,
  LEGAL_UPDATED,
  PAGE_BACK_LINK,
  PAGE_KICKER,
  PAGE_TITLE,
} from "@/features/shell/pageStyles";

/** A fact only the operator can supply. */
export function Fill({ children }: { children: ReactNode }) {
  return <span className={LEGAL_PLACEHOLDER}>[{children}]</span>;
}

/** Shown on both legal pages until every placeholder is filled. */
export function DraftNote() {
  return (
    <p className={LEGAL_DRAFT_NOTE} role="note">
      Draft. Text in brackets is still to be confirmed by the operator, and this
      page has not yet been reviewed by a lawyer.
    </p>
  );
}

const DATA_TABLE: { what: string; why: string; basis: ReactNode; kept: ReactNode }[] = [
  {
    // readers.email, password_hash (Argon2id), display_name
    what: "Your email address, first name and password (we store only a one-way hash of the password, never the password itself)",
    why: "To create your account and sign you in",
    basis: "Providing the account you asked for",
    kept: "Until you delete your account",
  },
  {
    // reader_folders, reader_saves
    what: "Your folders and the articles you save",
    why: "To keep your shelf across devices",
    basis: "Providing the account you asked for",
    kept: "Until you remove them or delete your account",
  },
  {
    // reader_taxonomy_selections, readers.onboarding_version / _completed_at
    what: "Your answers to our questions about what interests you: the areas, subtopics, goals and trends you pick. Some of them, such as menopause support or anxiety management, may say something about your health",
    why: "To put matching articles first in your feed, and for nothing else. Answering is optional: you can skip the questions",
    basis: <Fill>legal basis for answers that may reveal health information, to be confirmed by a lawyer</Fill>,
    kept: "Until you change or clear them on your profile, or delete your account",
  },
  {
    // readers.newsletter - a stored choice; nothing sends email yet
    what: "Whether you asked for the newsletter",
    why: "To record your choice. We do not send a newsletter yet; if we start, we will only send it to people who asked",
    basis: "Your consent, which you can withdraw on your profile at any time",
    kept: "Until you switch it off or delete your account",
  },
  {
    // contact_requests: name, email, link?, note - also emailed to the editorial inbox
    what: "What you send through “Let us know”: your name, your email, a link if you add one, and your message",
    why: "To read your request and reply to it",
    basis: "Responding to your request; our legitimate interest in running the publication",
    kept: <Fill>retention period for contact messages</Fill>,
  },
  {
    // security/login_throttle.py - in memory only
    what: "Your IP address and the email address used when you sign in, confirm deleting your account, or send a message",
    why: "To block password guessing and spam",
    basis: "Our legitimate interest in keeping accounts secure",
    kept: "In server memory only, never written to our database; it stops having any effect within about an hour and is lost when the server restarts",
  },
  {
    // uvicorn access log
    what: "Server logs: IP address, time, and the address of the page or file requested",
    why: "To run the service, fix faults and investigate abuse",
    basis: "Our legitimate interest in operating a secure service",
    kept: <Fill>log retention period</Fill>,
  },
];

export function PrivacyRoute() {
  usePageMeta("Privacy");
  return (
    <main className={LEGAL_PAGE}>
      <Link to="/" className={PAGE_BACK_LINK}>
        ← Feed
      </Link>
      <div className={PAGE_KICKER}>Privacy</div>
      <h1 className={PAGE_TITLE}>How we handle your information</h1>
      <p className={LEGAL_UPDATED}>
        Last updated: <Fill>date of publication</Fill>
      </p>

      <DraftNote />

      <h2 className={LEGAL_H2}>Who we are</h2>
      <p className={LEGAL_P}>
        You.th is run by <Fill>legal name of the operator</Fill>,{" "}
        <Fill>legal form and registration number</Fill>, of{" "}
        <Fill>postal address</Fill>. We decide how the information described here
        is used (in privacy-law terms, we are its controller and the owner of the
        database). Write to us about anything on this page at{" "}
        <Fill>privacy contact email</Fill>.
      </p>

      <h2 className={LEGAL_H2}>You can read everything without an account</h2>
      <p className={LEGAL_P}>
        The feed and every article are public. You only give us information if you
        create an account or send us a message. You are not legally required to give
        us any of it; without it we simply cannot run an account for you or reply
        to you.
      </p>

      <h2 className={LEGAL_H2}>What we collect, why, and for how long</h2>
      <div className="overflow-x-auto">
        <table className={LEGAL_TABLE}>
          <thead>
            <tr>
              <th scope="col" className={LEGAL_TH}>Information</th>
              <th scope="col" className={LEGAL_TH}>Why</th>
              <th scope="col" className={LEGAL_TH}>Legal basis</th>
              <th scope="col" className={LEGAL_TH}>Kept for</th>
            </tr>
          </thead>
          <tbody>
            {DATA_TABLE.map((row) => (
              <tr key={row.what}>
                <td className={LEGAL_TD}>{row.what}</td>
                <td className={LEGAL_TD}>{row.why}</td>
                <td className={LEGAL_TD}>{row.basis}</td>
                <td className={LEGAL_TD}>{row.kept}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h2 className={LEGAL_H2}>What we do not do</h2>
      <ul className={LEGAL_LIST}>
        <li>We do not use analytics, advertising or tracking tools, and we set no cookies.</li>
        <li>We do not sell or rent your information, or share it for advertising.</li>
        <li>
          We do not track what you read or guess your interests. The only
          personalisation is putting articles that fit your own answers first; nothing is
          hidden from you because of them, and they never change how we rate the evidence.
        </li>
      </ul>

      {/* No consent banner, deliberately: the site sets no cookies, and all
          three storage items are strictly necessary for something the reader asked
          for (ePrivacy Art 5(3) exemption; the PPA's position is notice for
          essential storage, opt-in for analytics/advertising). Adding any
          analytics, pixel or third-party embed that stores an identifier
          changes that - see COMPLIANCE_AUDIT.md §4.2. */}
      <h2 className={LEGAL_H2}>Cookies and browser storage</h2>
      <p className={LEGAL_P}>
        You.th sets no cookies. We keep up to three small items in your browser&rsquo;s
        local storage instead. None is used to track you, and each is needed for
        something you asked for, so we do not ask for consent to them:
      </p>
      <ul className={LEGAL_LIST}>
        <li>
          <code>youth.reader.token</code> &mdash; keeps you signed in for up to 30
          days. Removed when you sign out.
        </li>
        <li>
          <code>youth.theme</code> &mdash; remembers whether you chose the light or
          dark theme.
        </li>
        <li>
          <code>youth.onboarding.draft</code> &mdash; your answers to our questions
          while you are still answering them, so a refresh does not lose them. Removed
          when you finish, skip or sign out.
        </li>
      </ul>
      <p className={LEGAL_P}>
        If you press play on a YouTube video inside an article, YouTube may then set
        its own cookies; see below. You can clear local storage at any time in your
        browser&rsquo;s settings.
      </p>

      <h2 className={LEGAL_H2}>Articles, AI, and your information</h2>
      <p className={LEGAL_P}>
        Articles are drafted with the help of AI models from published scientific
        studies, checked automatically against those studies, and then read and
        approved by a member of our editorial team before they are published. Some
        illustrations may be generated by an AI image model.
      </p>
      {/* imagery/huggingface.py: HF Inference Providers, only when IMAGE_PROVIDER is
          set; the prompt is built from the article (imagery/), never reader data */}
      <p className={LEGAL_P}>
        When an illustration is generated, its description, which contains nothing
        about you, is sent to Hugging Face&rsquo;s inference service, which passes it
        to the image model&rsquo;s host to draw.
      </p>
      <p className={LEGAL_P}>
        Your account details, saved articles and messages are not used to write
        articles and are not sent to any AI model provider.
      </p>

      {/* Same text as docs/privacy.html#youtube, which YouTube's API review reads.
          Change both together. */}
      <h2 className={LEGAL_H2} id="youtube">YouTube API Services</h2>
      <p className={LEGAL_P}>
        You.th uses YouTube API Services. We use them only to learn which wellness
        topics people are making and watching videos about, so that our editors can
        decide which questions to research. We do not ask you to connect a YouTube or
        Google account for this, and we do not access any private YouTube data.
      </p>
      {/* social/youtube.py: snippet (title, description[:1000], channelId,
          channelTitle, publishedAt) and statistics; NULL when hidden */}
      <p className={LEGAL_P}>
        <strong>What we collect.</strong> Through the YouTube Data API we search
        public videos for wellness words and read their public details: the
        video&rsquo;s ID and link, title, the first part of its description, the
        channel&rsquo;s ID and name, when it was published, and its public view, like
        and comment counts. Where a channel hides a count, we record it as unknown.
      </p>
      {/* intel/reader.py::local_call: Ollama or llama-server only, None on the hosted path */}
      <p className={LEGAL_P}>
        <strong>How we use it.</strong> We count how many videos and how many
        different channels discuss a topic, and how quickly their views grow. A
        language model that runs on our own computer reads the titles and
        descriptions to name the topic and any product mentioned. YouTube data is not
        sent to any outside AI provider.
      </p>
      {/* no api/public route reads social_* or research_* tables */}
      <p className={LEGAL_P}>
        <strong>Who sees it.</strong> Only our editors, inside our private review
        tool, where the search words, the topics found and the videos behind them are
        shown as suggestions. We do not republish YouTube videos, titles,
        descriptions, channel names or counts on You.th, and we do not share YouTube
        data with anyone. An editor may decide to research a suggested topic; the
        article is then written from scientific studies, not from the videos.
      </p>
      {/* social_track_days 21, social_retention_days 28 (social/store prune);
          research/service.py::prune_youtube_items, 28 days */}
      <p className={LEGAL_P}>
        <strong>How long we keep it.</strong> We refresh a video&rsquo;s details
        while it is under 21 days old. A video we have not refreshed for 28 days is
        deleted, together with every count and reading we stored for it, and a video
        YouTube no longer returns is deleted when we next check it. Our weekly topic
        search also keeps the links and titles of the videos it found beside each
        topic; those are removed 28 days after the search. We keep the topic names we
        found and our own counts for them, which contain no video, title or channel
        details.
      </p>
      <p className={LEGAL_P}>
        YouTube&rsquo;s use of information is governed by the{" "}
        <a
          href="https://policies.google.com/privacy"
          className="underline"
          rel="noreferrer"
          target="_blank"
        >
          Google Privacy Policy
        </a>
        , and YouTube content by the{" "}
        <a
          href="https://www.youtube.com/t/terms"
          className="underline"
          rel="noreferrer"
          target="_blank"
        >
          YouTube Terms of Service
        </a>
        . Questions or complaints about how we use YouTube data can be sent to{" "}
        <Fill>privacy contact email</Fill>.
      </p>

      {/* GDPR Art 14: social_posts.creator_name / creator_platform_id are personal
          data about people who never gave them to us. Same text as
          docs/privacy.html#creators. */}
      <h2 className={LEGAL_H2} id="creators">
        People whose public videos we read
      </h2>
      <p className={LEGAL_P}>
        If you publish videos on YouTube, our topic research may read the public
        details of some of them through YouTube API Services: a video&rsquo;s title,
        the start of its description and its public counts, and your channel&rsquo;s
        name and ID. We do this to learn which wellness topics people are discussing,
        relying on our legitimate interest in choosing what to research. You did not
        give these details to us, which is why we describe them here.
      </p>
      <p className={LEGAL_P}>
        Only our editors see them, in our private review tool. We never publish them,
        never contact you, and never combine them with anything else about you, and we
        keep them only as long as described above. You can object, or ask us to delete
        what we hold about your channel, by writing to{" "}
        <Fill>privacy contact email</Fill> with your channel&rsquo;s name or link.
      </p>

      <h2 className={LEGAL_H2}>Who else receives information</h2>
      <ul className={LEGAL_LIST}>
        <li>
          Our hosting provider, <Fill>hosting provider and server location</Fill>,
          which stores the database and runs the service on our behalf.
        </li>
        <li>
          <strong>Google (Gmail).</strong> A copy of each message you send through
          &ldquo;Let us know&rdquo; is emailed to our editorial team&rsquo;s Gmail
          inbox, so that it is read and answered.
        </li>
        <li>
          <strong>YouTube (Google).</strong> Some articles include a video. On those
          pages your browser loads the video&rsquo;s still image from Google&rsquo;s
          server <code>i.ytimg.com</code>, which receives your IP address. The video
          player itself, from <code>youtube-nocookie.com</code>, loads only when you
          press play; from then on{" "}
          <a
            href="https://policies.google.com/privacy"
            className="underline"
            rel="noreferrer"
            target="_blank"
          >
            Google&rsquo;s privacy policy
          </a>{" "}
          applies.
        </li>
        <li>
          <strong>Google sign-in.</strong> If you choose &ldquo;Sign in with
          Google&rdquo;, Google tells us your email address and name, and that it has
          confirmed the address; we keep those as your account details and nothing
          else from your Google account. Google&rsquo;s sign-in button loads from{" "}
          <code>accounts.google.com</code> only while the sign-in window is open, and
          Google&rsquo;s privacy policy applies to it. We use your Google name and
          email only for your account, never for advertising, and never sell or share
          them. You can remove You.th&rsquo;s access at any time on your{" "}
          <a
            href="https://myaccount.google.com/permissions"
            className="underline"
            rel="noreferrer"
            target="_blank"
          >
            Google account permissions page
          </a>
          .
        </li>
        <li>
          Authorities, if the law requires us to disclose information, and only what
          it requires.
        </li>
      </ul>
      {/* Production sources only (google_trends, google_news, and ddgs are
          dev-only and disabled when ENVIRONMENT=production): retrieval
          ENABLED_PROVIDERS; config.research_enabled_sources (rss, gdelt, news:
          News API or Currents, web: Brave, youtube, wikipedia); products/ openFDA. Queries are built
          from topics, never readers. */}
      <p className={LEGAL_P}>
        To find studies and see which topics people are discussing, we send searches
        to research databases and public sources: PubMed, Europe PMC, OpenAlex,
        openFDA, Brave Search, News API, Currents, GDELT, Wikipedia, YouTube and
        publishers&rsquo; news feeds. Those searches contain topic words only, never
        anything about you.
      </p>

      <h2 className={LEGAL_H2}>International transfers</h2>
      <p className={LEGAL_P}>
        We are based in Israel. Your information is stored in{" "}
        <Fill>country or region of the servers</Fill>. The European Commission and
        the United Kingdom recognise Israel as providing an adequate level of data
        protection. <Fill>Describe any transfer outside Israel or the EEA and its safeguard, or remove this sentence</Fill>
      </p>

      <h2 className={LEGAL_H2}>Your rights, and how to use them</h2>
      <ul className={LEGAL_LIST}>
        <li>
          <strong>See and download your information.</strong> On{" "}
          <Link to="/you" className="underline">
            your profile
          </Link>
          , &ldquo;Download my data&rdquo; gives you a file with everything your
          account holds.
        </li>
        <li>
          <strong>Correct it.</strong> Change or clear your content preferences, and
          change your newsletter choice, on your profile. To change your name or email address, write to us.
        </li>
        <li>
          <strong>Delete it.</strong> &ldquo;Delete my account&rdquo; on your
          profile erases your account, preferences, folders and saved articles at once. Copies in
          our backups are removed when those backups expire, within{" "}
          <Fill>backup retention period</Fill>. To delete messages you sent us
          (including the copy in our mailbox), or if you cannot sign in, write to us.
        </li>
        <li>
          <strong>Withdraw consent.</strong> Switch the newsletter off on your
          profile at any time.
        </li>
        <li>
          <strong>Object or restrict.</strong> Where we rely on legitimate
          interests, you can object; write to us.
        </li>
        <li>
          <strong>Complain.</strong> You can complain to Israel&rsquo;s Privacy
          Protection Authority, and if you are in the EU or UK, to your local data
          protection authority.
        </li>
      </ul>
      <p className={LEGAL_P}>
        When you write to us we may ask you to confirm you control the email address
        concerned, so that nobody else can obtain or erase your information. We
        answer within <Fill>response time, e.g. 30 days</Fill>.
      </p>
      <p className={LEGAL_P}>
        <Fill>EU / UK representative, if one is appointed, or remove</Fill>
      </p>

      <h2 className={LEGAL_H2}>Security</h2>
      <p className={LEGAL_P}>
        Passwords are stored only as Argon2id hashes. Sign-in and the contact form
        are rate-limited. Only our editorial staff can read contact messages, and
        they sign in separately from readers. No system is perfectly secure; if a
        breach affects you, we will tell you and the relevant authorities as the law
        requires.
      </p>

      <h2 className={LEGAL_H2}>Children</h2>
      <p className={LEGAL_P}>
        You.th is written for adults and is not directed at children. Accounts are
        for people aged <Fill>minimum age</Fill> or over.
      </p>

      <h2 className={LEGAL_H2}>Changes</h2>
      <p className={LEGAL_P}>
        If we change how we use your information, we will update this page and its
        date, and tell account holders by <Fill>notice method</Fill> before a
        material change takes effect.
      </p>

      <p className={LEGAL_P}>
        See also our{" "}
        <Link to="/terms" className="underline">
          terms of use
        </Link>
        .
      </p>
    </main>
  );
}
