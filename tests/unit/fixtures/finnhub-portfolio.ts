// Different stories, not rewrites or syndicated copies of the same story.
const headlines = [
    'NVIDIA reports quarterly revenue above Wall Street estimates',
    'NVIDIA opens chip packaging research campus in Taiwan',
    'NVIDIA appoints independent director after shareholder vote',
    'NVIDIA unveils compact robotics platform for warehouse operators',
    'NVIDIA cuts gaming graphics card prices amid retail slowdown',
    'NVIDIA sells minority stake in cloud computing venture',
];
export const olderIberdrola = {
    headline: 'Iberdrola raises dividend after profit growth in renewables',
    summary: 'Shareholders will receive a higher cash distribution following the utility earnings report.',
    source: 'Reuters', datetime: 1_699_900_000, id: 7, url: 'https://news.example/ibe-1',
};
const nvidia = headlines.map((headline, index) => ({
    headline, summary: headline, source: 'Reuters', datetime: 1_700_000_000 - index * 60,
    id: index + 1, url: `https://news.example/nvda-${index}`,
}));
export const nvidiaWithDuplicate = [
    ...nvidia,
    { ...nvidia[0], id: 8, url: `${nvidia[0].url}?utm_source=feed`, datetime: nvidia[0].datetime - 1 },
];
