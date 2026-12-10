#include <chrono>
#include <iostream>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include <mata/applications/strings.hh>
#include <mata/nfa/builder.hh>

static mata::Word word(std::string_view text) { return {text.begin(), text.end()}; }

int main(int argc, char** argv) {
	constexpr std::string_view repeat_option{"--application-repeat="};
	int repeats{1};
	if (argc > 1 && std::string_view{argv[1]}.starts_with(repeat_option)) {
		repeats = std::stoi(std::string{std::string_view{argv[1]}.substr(repeat_option.size())});
		++argv;
		--argc;
	}
	if (repeats < 1 || argc != 4) {
		std::cerr << "usage: nft-replace-regex [--application-repeat=N] ALPHABET REGEX REPLACEMENT < PAIRS\n"
					 "PAIRS: alternating INPUT and EXPECTED lines (long words exceed the argument size limit)\n";
		return 2;
	}
	std::vector<std::string> lines;
	for (std::string line; std::getline(std::cin, line);) { lines.push_back(std::move(line)); }
	if (lines.size() % 2 != 0) {
		std::cerr << "odd number of INPUT/EXPECTED lines\n";
		return 2;
	}
	const mata::EnumAlphabet alphabet{mata::utils::OrdVector<mata::Symbol>{word(argv[1])}};
	auto pattern = mata::nfa::determinize(mata::nfa::builder::create_from_regex(argv[2], false));
	const auto replacement = word(argv[3]);
	using Clock = std::chrono::steady_clock;
	const auto start = Clock::now();
	const auto nft =
		mata::applications::strings::replace::replace_reluctant_regex(std::move(pattern), replacement, &alphabet);
	const auto elapsed = Clock::now() - start;
	std::vector<Clock::duration> applications;
	for (size_t i = 0; i < lines.size(); i += 2) {
		const auto input = word(lines[i]);
		Clock::duration application{};
		for (int repeat = 0; repeat < repeats; ++repeat) {
			const auto apply_start = Clock::now();
			const auto image = nft.apply(input).to_nfa_move();
			application += Clock::now() - apply_start;
			if (repeat == 0 &&
				!mata::nfa::are_equivalent(image, mata::nfa::builder::create_single_word_nfa(word(lines[i + 1])))) {
				std::cerr << "unexpected image for '" << lines[i] << "', expected exactly '" << lines[i + 1] << "'\n";
				return 1;
			}
		}
		applications.push_back(application);
	}
	using Ns = std::chrono::nanoseconds;
	std::cout << '[' << std::chrono::duration_cast<Ns>(elapsed).count() << ",[";
	for (size_t i = 0; i < applications.size(); ++i) {
		std::cout << (i ? "," : "") << std::chrono::duration_cast<Ns>(applications[i]).count();
	}
	std::cout << "],null,null]\n";
}
