# Contributing to A4A - Distributed AI Platform

Thank you for your interest in contributing to A4A! We welcome contributions from the community and are pleased to have you join us.

## 🌟 Ways to Contribute

- **🐛 Bug Reports**: Help us identify and fix issues
- **💡 Feature Requests**: Suggest new features or improvements
- **📝 Documentation**: Improve our docs and guides
- **💻 Code Contributions**: Submit bug fixes or new features
- **🧪 Testing**: Help test new features and report issues
- **🎨 Design**: Improve UI/UX and visual elements

## 🚀 Getting Started

### Prerequisites

- Python 3.9+
- Node.js 16+
- Docker 20.10+
- Kubernetes 1.24+
- Git

### Development Setup

1. **Fork and Clone**
   ```bash
   git clone https://github.com/your-username/a4a.git
   cd a4a
   ```

2. **Set up Python Environment**
   ```bash
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. **Set up Frontend**
   ```bash
   cd client/web
   npm install
   npm start
   ```

4. **Run Tests**
   ```bash
   # Backend tests
   python -m pytest tests/

   # Frontend tests
   cd client/web
   npm test
   ```

## 📋 Development Guidelines

### Code Style

**Python**
- Follow PEP 8 style guide
- Use type hints where possible
- Maximum line length: 88 characters
- Use `black` for code formatting
- Use `flake8` for linting

**TypeScript/React**
- Follow Airbnb style guide
- Use ESLint and Prettier
- Prefer functional components with hooks
- Use TypeScript for type safety

**General**
- Write clear, descriptive commit messages
- Add comments for complex logic
- Include docstrings for functions and classes
- Write tests for new features

### Commit Message Format

```
<type>(<scope>): <description>

[optional body]

[optional footer]
```

**Types:**
- `feat`: New feature
- `fix`: Bug fix
- `docs`: Documentation changes
- `style`: Code style changes
- `refactor`: Code refactoring
- `test`: Adding or updating tests
- `chore`: Maintenance tasks

**Examples:**
```
feat(api): add image generation endpoint
fix(worker): resolve memory leak in model loading
docs(readme): update installation instructions
```

## 🔄 Pull Request Process

1. **Create a Branch**
   ```bash
   git checkout -b feature/your-feature-name
   ```

2. **Make Changes**
   - Write clean, well-documented code
   - Add tests for new functionality
   - Update documentation as needed

3. **Test Your Changes**
   ```bash
   # Run all tests
   ./scripts/run-tests.sh
   
   # Check code style
   black --check .
   flake8 .
   ```

4. **Commit and Push**
   ```bash
   git add .
   git commit -m "feat: add your feature description"
   git push origin feature/your-feature-name
   ```

5. **Create Pull Request**
   - Use the PR template
   - Provide clear description of changes
   - Link related issues
   - Request review from maintainers

### Pull Request Checklist

- [ ] Code follows project style guidelines
- [ ] Self-review of code completed
- [ ] Tests added for new functionality
- [ ] All tests pass
- [ ] Documentation updated
- [ ] No breaking changes (or clearly documented)
- [ ] Commit messages follow convention

## 🐛 Bug Reports

When filing a bug report, please include:

- **Environment**: OS, Python version, Kubernetes version
- **Steps to Reproduce**: Clear, numbered steps
- **Expected Behavior**: What should happen
- **Actual Behavior**: What actually happens
- **Screenshots**: If applicable
- **Logs**: Relevant error messages or logs

Use our [bug report template](.github/ISSUE_TEMPLATE/bug_report.md).

## 💡 Feature Requests

For feature requests, please include:

- **Problem Statement**: What problem does this solve?
- **Proposed Solution**: How should it work?
- **Alternatives**: Other solutions considered
- **Additional Context**: Screenshots, mockups, etc.

Use our [feature request template](.github/ISSUE_TEMPLATE/feature_request.md).

## 📚 Documentation

Help improve our documentation:

- **API Docs**: Update OpenAPI specifications
- **User Guides**: Improve installation and usage guides
- **Developer Docs**: Add architecture and design docs
- **Examples**: Create tutorials and code examples

## 🧪 Testing

We use several testing approaches:

- **Unit Tests**: Test individual components
- **Integration Tests**: Test component interactions
- **E2E Tests**: Test complete user workflows
- **Performance Tests**: Benchmark critical paths

### Running Tests

```bash
# All tests
./scripts/run-tests.sh

# Unit tests only
python -m pytest tests/unit/

# Integration tests
python -m pytest tests/integration/

# Frontend tests
cd client/web && npm test
```

## 🏗️ Architecture Guidelines

When contributing code:

- **Microservices**: Keep services loosely coupled
- **API Design**: Follow RESTful principles
- **Error Handling**: Use consistent error responses
- **Logging**: Add structured logging
- **Monitoring**: Include metrics and health checks
- **Security**: Follow security best practices

## 📞 Getting Help

- **💬 Discord**: Join our [community chat](https://discord.gg/distributed-ai)
- **📧 Email**: Contact maintainers at dev@distributed-ai.com
- **📖 Docs**: Check our [documentation](docs/)
- **🐛 Issues**: Search existing [GitHub issues](https://github.com/chuangyeshuo/a4a/issues)

## 🎉 Recognition

Contributors will be recognized in:

- **README**: Listed in contributors section
- **Releases**: Mentioned in release notes
- **Community**: Highlighted in community channels

## 📄 License

By contributing to A4A, you agree that your contributions will be licensed under the MIT License.

---

Thank you for contributing to A4A! 🚀