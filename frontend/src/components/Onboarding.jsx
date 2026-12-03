export default function Onboarding({ onChoose }) {
  return (
    <div className="onboard">
      <h2>Who are you finding leads for?</h2>
      <p className="sub">You can switch any time. Your last inputs are remembered for each.</p>
      <div className="choices">
        <button type="button" className="choice" onClick={() => onChoose("freelancer")}>
          <span className="choice-title">I’m a freelancer</span>
          <span className="choice-body">
            Add your skills. The agents find job listings, hiring posts and companies that need them, each with
            someone to contact.
          </span>
        </button>
        <button type="button" className="choice" onClick={() => onChoose("business")}>
          <span className="choice-title">I sell a service or product</span>
          <span className="choice-body">
            Describe what you sell and who buys it, or point to your website. The agents find those people and
            their contact details.
          </span>
        </button>
      </div>
    </div>
  );
}
