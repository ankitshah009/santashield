import { ArrowUpRight, CirclePause, ShieldCheck, TreePine, ArrowRight } from 'lucide-react'
import { Brand } from './Desk'
import { AccessControls, LoginControls } from '../app/auth/Logout'
import styles from '../app/login/login.module.css'

type Options = { desktop?: boolean; workos?: boolean; operator?: boolean; failed?: boolean }

export default function UseCase({
  desktop = false,
  workos = false,
  operator = false,
  failed = false,
}: Options) {
  return (
    <main className={styles.surface}>
      <div className={styles.inside}>
        <header className={styles.header}>
          <Brand />
          <nav aria-label="About SantaShield">
            <a href="#how-it-works">How it works</a>
            <a href="https://aubric.ai" target="_blank" rel="noreferrer">
              Aubric.ai <ArrowUpRight aria-hidden />
            </a>
            {desktop ? (
              <span className={styles.desktop}>Desktop</span>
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
            <h1>
              Stop ad overspend <em>before launch.</em>
            </h1>
            <p>
              Your client approved a <strong>$5,000</strong> holiday campaign. The ad platform saved{' '}
              <strong>$50,000</strong>.
            </p>
            <p>
              SantaShield checks the saved ad against the signed approval and pauses the launch if
              the budget, copy or destination changes.
            </p>
            <LoginControls desktop={desktop} />
            {failed && (
              <p role="alert" className={styles.error}>
                WorkOS could not complete sign-in. Start again or open the sample campaign.
              </p>
            )}
            <small>Fictional campaign · No real ad spend</small>
          </div>
          <figure className={styles.photo} aria-label="Evergreen Toys campaign launch decision">
            <div className={styles.client}>
              <span className={styles.pine}>
                <TreePine aria-hidden />
              </span>
              <div>
                <strong>Evergreen Toys</strong>
                <small>Holiday collection · Meta Ads US</small>
              </div>
            </div>
            <figcaption className={styles.verdict}>
              <div className={styles.paused}>
                <CirclePause />
                Launch paused <span>8 of 9 fields match</span>
              </div>
              <div className={styles.figures}>
                <div>
                  <span>
                    <ShieldCheck />
                    Signed budget
                  </span>
                  $5,000
                </div>
                <ArrowRight aria-hidden />
                <div>
                  <span>Publisher budget</span>$50,00<em>0</em>
                </div>
              </div>
              <div className={styles.meter}>
                <span />
              </div>
              <div className={styles.impact}>
                <b>$45,000 over budget</b>
                <span>10× approved</span>
              </div>
            </figcaption>
          </figure>
        </section>
        <section id="how-it-works" className={styles.workflow} aria-label="How it works">
          <div>
            <span>01</span>
            <div>
              <h2>Capture approval</h2>
              <p>
                Pair the ad that passed Aubric review with the buyer’s signed budget and launch
                settings.
              </p>
            </div>
          </div>
          <div>
            <span>02</span>
            <div>
              <h2>Catch last-minute edits</h2>
              <p>
                Compare all nine fields, including the image and landing page. Even a one-cent
                change pauses launch.
              </p>
            </div>
          </div>
          <div>
            <span>03</span>
            <div>
              <h2>Sign the final revision</h2>
              <p>
                Restore the approved version. On desktop, sign that revision with a key from
                1Password and export the receipt.
              </p>
            </div>
          </div>
        </section>
      </div>
    </main>
  )
}
