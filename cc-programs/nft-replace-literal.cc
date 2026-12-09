#include <chrono>
#include <iostream>
#include <string_view>

#include <mata/applications/strings.hh>
#include <mata/nfa/builder.hh>

static mata::Word word(std::string_view text) { return {text.begin(), text.end()}; }

int main(int argc, char** argv) {
	const bool reduce = argc > 1 && std::string_view{argv[1]} == "--reduce";
	if (reduce) {
		++argv;
		--argc;
	}
	if (argc < 6 || (argc - 4) % 2 != 0) {
		std::cerr << "usage: nft-replace-literal [--reduce] ALPHABET PATTERN REPLACEMENT INPUT EXPECTED ...\n";
		return 2;
	}
	using Clock = std::chrono::steady_clock;
	const mata::EnumAlphabet alphabet{mata::utils::OrdVector<mata::Symbol>{word(argv[1])}};
	const auto pattern = word(argv[2]);
	const auto replacement = word(argv[3]);
	const auto start = Clock::now();
	auto nft = mata::applications::strings::replace::replace_reluctant_literal(pattern, replacement, &alphabet);
	const auto elapsed = Clock::now() - start;
	Clock::duration reduction{};
	if (reduce) {
		const auto reduce_start = Clock::now();
		auto reduced = mata::nft::reduce(nft);
		reduction = Clock::now() - reduce_start;
		nft = std::move(reduced);
	}
	Clock::duration application{};
	for (int i = 4; i < argc; i += 2) {
		const auto input = word(argv[i]);
		const auto apply_start = Clock::now();
		const auto image = nft.apply(input).to_nfa_move();
		application += Clock::now() - apply_start;
		if (!mata::nfa::are_equivalent(image, mata::nfa::builder::create_single_word_nfa(word(argv[i + 1])))) {
			std::cerr << "unexpected image for " << argv[i] << '\n';
			return 1;
		}
	}
	using Ns = std::chrono::nanoseconds;
	std::cout << std::chrono::duration_cast<Ns>(elapsed).count() << ' '
			  << std::chrono::duration_cast<Ns>(application).count() << ' ' << nft.num_of_states() << ' '
			  << nft.delta.num_of_transitions();
	if (reduce) { std::cout << ' ' << std::chrono::duration_cast<Ns>(reduction).count(); }
	std::cout << '\n';
}
