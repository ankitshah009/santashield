import { ArrowUpRight, CirclePause, ShieldCheck, TreePine, ArrowRight } from 'lucide-react'
import Link from 'next/link'
import type { Role } from '../lib/auth'
import { Brand } from './Desk'
import PersonalAgent from './PersonalAgent'
import { AccessControls, CampaignDemo, LoginControls } from '../app/auth/Logout'
import styles from '../app/login/login.module.css'

type Options = {
  desktop?: boolean
  workos?: boolean
  operator?: boolean
  failed?: boolean
  role?: Role
}

export default function UseCase({
  desktop = false,
  workos = false,
  operator = false,
  failed = false,
  role,
}: Options) {
  return (
    <main className={styles.surface}>
      <div className={styles.inside}>
        <header className={styles.header}>
          <Brand />
          {!desktop && (
            <nav className={styles.sections} aria-label="Product">
              <Link id="open-grok" href="/grok" prefetch={false}>
                Grok Bot
              </Link>
              <a href="#personal-agent">Personal agents</a>
              <Link href="/verify" prefetch={false}>
                Verify an audit
              </Link>
            </nav>
          )}
          <nav aria-label="About SantaShield" className={styles.access}>
            {desktop && <a href="#how-it-works">How it works</a>}
            <a href="https://aubric.ai" target="_blank" rel="noreferrer">
              Aubric.ai <ArrowUpRight aria-hidden />
            </a>
            {desktop ? (
              <span className={styles.desktop}>Desktop</span>
            ) : role === 'operator' ? (
              <Link href="/operator" className={styles.workos} prefetch={false}>
                Inspector <ArrowUpRight />
              </Link>
            ) : (
              <AccessControls operator={operator} workos={workos} />
            )}
          </nav>
        </header>
        <section className={styles.hero} aria-label="Campaign launch review">
          <div className={styles.intro}>
            <div className={styles.kicker}>
              <span /> For paid media teams
            </div>
            {desktop ? (
              <h1>
                Catch budget errors <em>before launch.</em>
              </h1>
            ) : (
              <h1>
                Catch a $45,000 <em>budget mistake.</em>
              </h1>
            )}
            {desktop ? (
              <>
                <p>
                  Your client approved <strong>$5,000</strong>. Someone entered{' '}
                  <strong>$50,000</strong> in Ads Manager.
                </p>
                <p>
                  Review the flagged ad, restore its approved budget and see what happens if the
                  publisher changes it again.
                </p>
              </>
            ) : (
              <>
                <p>
                  The client approved $5,000. Ads Manager says $50,000. SantaShield checks the saved
                  campaign against the approval before launch.
                </p>
                <p>
                  Even correct campaigns can add up to too much. Try{' '}
                  <strong>three ad accounts</strong> sharing one <strong>$5,000 limit</strong>.
                </p>
              </>
            )}
            <LoginControls desktop={desktop} />
            {failed && (
              <p role="alert" className={styles.error}>
                WorkOS could not complete sign-in. Start again or open the sample campaign.
              </p>
            )}
          </div>
          <figure className={styles.photo} aria-label="Evergreen Toys campaign launch decision">
            <div className={styles.client}>
              <span className={styles.pine}>
                <TreePine aria-hidden />
              </span>
              <div>
                <strong>Evergreen Toys</strong>
                <small>Example · Meta Ads US</small>
              </div>
            </div>
            <figcaption className={styles.verdict}>
              <div className={styles.paused}>
                <CirclePause />
                Needs review <span>Lifetime budget</span>
              </div>
              <div className={styles.figures}>
                <div>
                  <span>
                    <ShieldCheck />
                    Client approved
                  </span>
                  $5,000
                </div>
                <ArrowRight aria-hidden />
                <div>
                  <span>Campaign export</span>$50,00<em>0</em>
                </div>
              </div>
              <div className={styles.meter}>
                <span />
              </div>
              <div className={styles.impact}>
                <b>$45,000 over budget</b>
                {desktop ? <span>10× approved</span> : <CampaignDemo desktop={false} role={role} />}
              </div>
            </figcaption>
          </figure>
        </section>
        <section id="how-it-works" className={styles.workflow} aria-label="How it works">
          <div>
            <span>01</span>
            <div>
              <h2>Request approval</h2>
              <p>
                Enter the campaign IDs and planned budget. Send the client a one-use approval link.
              </p>
            </div>
          </div>
          <div>
            <span>02</span>
            <div>
              <h2>Check the export</h2>
              <p>
                Upload a campaign CSV. See missing approvals, changed amounts and daily budgets
                entered as lifetime totals.
              </p>
            </div>
          </div>
          <div>
            <span>03</span>
            <div>
              <h2>Check the shared limit</h2>
              <p>
                Reserve each campaign’s budget against one client limit. Your team still controls
                launches in the ad platform.
              </p>
            </div>
          </div>
        </section>
        {!desktop && <PersonalAgent />}
        <section className={styles.pilot} aria-label="Agency pilot">
          <div>
            <h2>Try it with one client for two weeks.</h2>
            <p>
              Bring a media plan and a campaign export. Compare the findings with your usual launch
              review, including any creative issues flagged by Aubric.
            </p>
          </div>
          <a
            className={styles.secondary}
            href="https://aubric.ai/contact?utm_source=santashield&amp;utm_medium=referral&amp;utm_campaign=agency_pilot"
            target="_blank"
            rel="noreferrer"
          >
            Talk to Aubric <ArrowUpRight aria-hidden />
          </a>
        </section>
      </div>
    </main>
  )
}
