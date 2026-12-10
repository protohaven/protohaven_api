import { useState } from 'react';

import { ET_TIME_ZONE } from './lib';

function genURL(url, user, base_url){
	if (user && user.neon_id) {
		// When logged in, we use an interstitial page to apply discounts for Eventbrite
		url = `${base_url}/member/goto_class?url=${encodeURIComponent(url)}`;
	}
	return url;
}

function gotoURL(url, user, base_url){
	window.open(genURL(url, user, base_url), '_blank').focus();
}

function ap(hours) {
	const h = hours % 12 || 12;
	return `${h}${hours >= 12 ? 'pm' : 'am'}`;
}
function dateStr(d1) {
	// Format in Eastern time so dates and times don't shift for
	// visitors in other browser timezones.
	const parts = new Intl.DateTimeFormat('en-US', {
		timeZone: ET_TIME_ZONE,
		weekday: 'short',
		month: 'short',
		day: 'numeric',
		hour: '2-digit',
		hour12: false,
	}).formatToParts(d1);
	const get = (type) => parts.find((p) => p.type === type)?.value;
	return `${get('weekday')}, ${get('month')} ${get('day')}, ${ap(Number(get('hour')))}`;
}

function FmtTimes( { times, expanded, onExpand, user, base_url } ) {
	times.sort((a, b) => a[1].d0 - b[1].d0);
	let expand = [];
	const EXPAND_THRESH = 2;
	for (let [evt_id, dd] of times) {
		let left = "";
		if (dd.capacity !== null && dd.capacity !== undefined && dd.sold !== null && dd.sold !== undefined) {
			if (dd.capacity - dd.sold > 0) {
				left = <span className="ph-discount">({dd.capacity - dd.sold} left)</span>;
			} else {
				left = <span className="ph-discount">(sold out)</span>;
			}
		}
		expand.push(<div key={evt_id}>
			<a
				href={genURL(dd.url, user, base_url)}
				target="_blank"
				rel="noopener noreferrer"
				onClick={(e) => {
					e.preventDefault();
					gotoURL(dd.url, user, base_url);
				}}
			>{dd.humanized_start || dateStr(dd.d0)}</a>
			&nbsp;{left}
		</div>);
		if (!expanded && expand.length >= EXPAND_THRESH) {
			break;
		}
	}

	return (<>
		{expand}
		{!expanded && times.length > EXPAND_THRESH && <div key="expand">(<a href="#" onClick={(e) => {onExpand(true); e.preventDefault();}}>{times.length-EXPAND_THRESH} more</a>)</div>}
	</>);
}

export function Item( {title, area, desc, levelDesc, age, features, img, times, humanized_info, visible, user, base_url} ) {
	const [expanded, setExpanded] = useState(false);
	let containerClass = "ph-item";
	if (!visible) {
		containerClass += " hidden";
	}
	let imgElem;
	if (img) {
		imgElem = (<div className="ph-img" style={{'backgroundImage': `url('${img}')`}}>
			<h3>{area}</h3>
		</div>);
		containerClass += " cell";
	} else {
		imgElem = <div className="ph-tag">{area}</div>;
		containerClass += " fullbleed";
	}
	const link = (times.length > 0) ? times[0][1].url : null;
	let hours = null;
	if (humanized_info) {
		hours = humanized_info;
	} else if (times.length > 0) {
		const h = Math.abs(times[0][1].d1 - times[0][1].d0)/(60*60*1000);
		if (h >= 12) {
			console.warn(`Bad hour calculation for event ${title}:`, times, h);
		} else if (h === 1) {
			hours = `Single ${h}h Class`;
		} else if (h && h % 1 === 0) {
			hours = `Single ${h}h Class`;
		} else if (h) {
			hours = `Single${h.toFixed(1)}h Class`;
		}
	}

	const price = ((times.length > 0) ? times[0][1].price : null) || null;
	const discount = ((times.length > 0) ? times[0][1].discount : null) || null;
	const total_remaining = times.map((t) => (t[1].capacity - t[1].sold) || 0).reduce((acc, curr) => acc+curr, 0);

	// Invalid ticketing info shouldn't prevent us from accessing a class - see ph-footer button
	const valid_ticketing = times.every((t) => (t[1].capacity !== undefined && t[1].sold !== undefined));

	return (<div className={containerClass} id={title}>
		<div className="ph-content">
			{imgElem}
			<h3 className="ph-title">{title}</h3>

			<div className="ph-desc">{desc}... (<a
				href={genURL(link, user, base_url)}
				target="_blank"
				rel="noopener noreferrer"
				onClick={(e) => {
					e.preventDefault();
					gotoURL(link, user, base_url);
				}}
			>more</a>)</div>
		</div>
		<div className="ph-fold">
			<div className="ph-features">
				<FmtTimes times={times} expanded={expanded} onExpand={setExpanded} user={user} base_url={base_url}/>
				<div>{hours}</div>
				<div>Ages {age}+</div>
				<div>{levelDesc}</div>
			</div>
			<button className="ph-footer" onClick={() => gotoURL(link, user, base_url)} disabled={valid_ticketing && !total_remaining}>
				{price !== null && <div className="ph-price">${price}</div>}
				{discount && <div className="ph-discount">(${discount} for members)</div>}
				{(price === null || price === undefined) && <div className="ph-price">...</div>}
			</button>
		</div>
	</div>);
}
